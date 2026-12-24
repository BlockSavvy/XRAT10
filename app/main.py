import logging
from typing import Optional

from fastapi import Depends, FastAPI, Form, HTTPException, Request
from fastapi.exception_handlers import http_exception_handler, request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from starlette.exceptions import HTTPException as StarletteHTTPException
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from sqlalchemy.orm import Session
from starlette.middleware.cors import CORSMiddleware
from starlette.middleware.sessions import SessionMiddleware

from app.core.config import get_settings
from app.core.security import enforce_rate_limit, require_admin
from app.db.models import Analysis, DailyUsage, MentionEvent
from app.db.session import get_db, init_db
from app.services.bot_credentials import (
    bot_oauth_status,
    bot_write_configured,
    is_configured_bot_account,
    upsert_bot_credential,
)
from app.services.oauth import OAuthError, fetch_access_token, fetch_request_token
from app.services.pipeline import AnalysisPipeline, analysis_view_model, get_or_create_usage
from app.services.urls import extract_tweet_id
from app.services.x_api import XAPIClient, XAPIError

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

settings = get_settings()
app = FastAPI(title="AskXRatio", version="2.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["GET", "POST"],
    allow_headers=["*"],
)
app.add_middleware(
    SessionMiddleware,
    secret_key=settings.SECRET_KEY,
    max_age=3600,
    same_site="lax",
    https_only=not settings.DEBUG,
)

app.mount("/static", StaticFiles(directory="app/static"), name="static")
templates = Jinja2Templates(directory="app/templates")


@app.on_event("startup")
def on_startup() -> None:
    init_db()


def current_user(request: Request):
    return request.session.get("user")


def render(request: Request, name: str, **context):
    payload = {"request": request, "current_user": current_user(request), "settings": get_settings()}
    payload.update(context)
    return templates.TemplateResponse(request, name, payload)


def error_page(request: Request, code: int, message: str):
    response = render(request, "error.html", error_code=code, error_message=message)
    response.status_code = code
    return response


@app.exception_handler(StarletteHTTPException)
async def styled_http_exception(request: Request, exc: StarletteHTTPException):
    if request.url.path.startswith("/api/"):
        return await http_exception_handler(request, exc)
    message = exc.detail if isinstance(exc.detail, str) else "Request failed."
    return error_page(request, exc.status_code, message)


@app.exception_handler(RequestValidationError)
async def styled_validation_exception(request: Request, exc: RequestValidationError):
    if request.url.path.startswith("/api/"):
        return await request_validation_exception_handler(request, exc)
    return error_page(request, 422, "That request could not be understood. Check the post URL or ID and try again.")


@app.get("/health")
async def health(db: Session = Depends(get_db)):
    cfg = get_settings()
    connected, username = bot_oauth_status(db)
    payload = {
        "ok": True,
        "app": cfg.APP_NAME,
        "handle": f"@{cfg.BOT_USERNAME}",
        "dry_run": cfg.BOT_DRY_RUN,
        "x_read_configured": cfg.x_read_configured,
        "xai_configured": cfg.xai_configured,
        "bot_oauth_connected": connected,
    }
    if connected and username:
        payload["bot_oauth_username"] = username
    return payload


@app.get("/", response_class=HTMLResponse)
async def home(request: Request, db: Session = Depends(get_db)):
    recent = db.query(Analysis).order_by(Analysis.created_at.desc()).limit(6).all()
    return render(request, "index.html", recent=recent, x_ready=get_settings().x_read_configured)


@app.get("/login", response_class=HTMLResponse)
async def login(request: Request):
    return render(request, "login.html", oauth_ready=get_settings().oauth_login_configured)


@app.get("/logout")
async def logout(request: Request):
    request.session.clear()
    return RedirectResponse("/", status_code=303)


@app.get("/auth/twitter")
async def twitter_auth(request: Request):
    try:
        token, secret, url = fetch_request_token(request)
        request.session["oauth_token"] = token
        request.session["oauth_token_secret"] = secret
        return RedirectResponse(url, status_code=303)
    except OAuthError as exc:
        return error_page(request, 503, str(exc))


@app.get("/callback")
async def callback(
    request: Request,
    oauth_token: Optional[str] = None,
    oauth_verifier: Optional[str] = None,
    db: Session = Depends(get_db),
):
    stored_token = request.session.get("oauth_token")
    stored_secret = request.session.get("oauth_token_secret")
    if not oauth_token or not oauth_verifier or stored_token != oauth_token or not stored_secret:
        return error_page(request, 400, "X login could not be verified. Please try again.")
    try:
        tokens = fetch_access_token(stored_token, stored_secret, oauth_verifier)
        request.session["user"] = {
            "id": tokens["user_id"],
            "username": tokens["screen_name"],
            "name": tokens["screen_name"],
            "profile_image_url": "",
        }
        request.session.pop("oauth_token", None)
        request.session.pop("oauth_token_secret", None)
        bot_credentials_saved = False
        cfg = get_settings()
        if is_configured_bot_account(tokens.get("user_id", ""), tokens.get("screen_name", ""), cfg):
            upsert_bot_credential(
                db,
                user_id=tokens["user_id"] or cfg.BOT_USER_ID,
                screen_name=tokens.get("screen_name") or cfg.BOT_USERNAME,
                access_token=tokens["access_token"],
                access_token_secret=tokens["access_token_secret"],
            )
            bot_credentials_saved = True
        return render(
            request,
            "auth_success.html",
            bot_credentials_saved=bot_credentials_saved,
            bot_username=cfg.bot_username or cfg.BOT_USERNAME,
        )
    except OAuthError as exc:
        return error_page(request, 400, str(exc))


@app.get("/dashboard", response_class=HTMLResponse)
async def dashboard(request: Request, db: Session = Depends(get_db)):
    analyses = db.query(Analysis).order_by(Analysis.created_at.desc()).all()
    mentions = db.query(MentionEvent).order_by(MentionEvent.created_at.desc()).limit(25).all()
    usage = get_or_create_usage(db)
    db.commit()
    total = len(analyses)
    avg_bot = round(sum(item.bot_percentage for item in analyses) / total, 1) if total else 0
    avg_agree = round(sum(item.true_agree for item in analyses) / total, 1) if total else 0
    drafts = [item for item in mentions if item.status == "draft"]
    stats = {
        "total_analyses": total,
        "avg_true_agree": avg_agree,
        "avg_bot_percentage": avg_bot,
        "drafts_waiting": len(drafts),
        "scans_today": usage.scans,
        "cache_hits_today": usage.cache_hits,
        "dry_run": get_settings().BOT_DRY_RUN,
    }
    return render(
        request,
        "dashboard.html",
        stats=stats,
        recent_analyses=analyses[:8],
        mentions=mentions,
        drafts=drafts,
    )


@app.get("/settings", response_class=HTMLResponse)
async def settings_page(request: Request, db: Session = Depends(get_db)):
    cfg = get_settings()
    connected, username = bot_oauth_status(db)
    return render(
        request,
        "settings.html",
        config_status={
            "x_read": cfg.x_read_configured,
            "x_write": bot_write_configured(cfg, db=db),
            "xai": cfg.xai_configured,
            "dry_run": cfg.BOT_DRY_RUN,
            "max_replies": cfg.MAX_REPLIES_PER_SCAN,
            "cache_ttl": cfg.CACHE_TTL_SECONDS,
            "daily_scan_cap": cfg.DAILY_SCAN_CAP,
            "model": cfg.XAI_MODEL,
            "database": "postgres" if cfg.sqlalchemy_url().startswith("postgresql") else "sqlite",
            "bot_oauth_connected": connected,
            "bot_oauth_username": username,
            "bot_username": cfg.bot_username or cfg.BOT_USERNAME,
        },
    )


@app.post("/analyze")
async def analyze(request: Request, post: str = Form(...), db: Session = Depends(get_db)):
    enforce_rate_limit(request)
    tweet_id = extract_tweet_id(post)
    if not tweet_id:
        return error_page(request, 400, "Paste a full X post URL or a numeric post ID.")
    try:
        pipeline = AnalysisPipeline(db)
        analysis = await pipeline.analyze_tweet(tweet_id, use_cache=True)
        return RedirectResponse(f"/analysis/{analysis.id}", status_code=303)
    except XAPIError as exc:
        return error_page(request, exc.status_code, str(exc))
    except Exception:
        logger.exception("Analyze failed")
        return error_page(request, 500, "Analysis failed. Try Demo Analysis or try again later.")


@app.post("/demo")
async def demo(request: Request, db: Session = Depends(get_db)):
    pipeline = AnalysisPipeline(db)
    analysis = await pipeline.analyze_demo()
    return RedirectResponse(f"/analysis/{analysis.id}", status_code=303)


@app.get("/analysis/{analysis_id}", response_class=HTMLResponse)
async def analysis_page(request: Request, analysis_id: int, db: Session = Depends(get_db)):
    analysis = db.query(Analysis).filter(Analysis.id == analysis_id).one_or_none()
    if not analysis:
        return error_page(request, 404, "That analysis was not found.")
    view = analysis_view_model(analysis)
    return render(request, "results.html", **view)


@app.get("/past_analyses", response_class=HTMLResponse)
async def past_analyses(request: Request, db: Session = Depends(get_db)):
    analyses = db.query(Analysis).order_by(Analysis.created_at.desc()).all()
    return render(request, "past_analyses.html", analyses=analyses)


@app.get("/api/v1/stats")
async def get_stats(db: Session = Depends(get_db)):
    analyses = db.query(Analysis).all()
    total = len(analyses)
    if total == 0:
        return JSONResponse(
            {
                "total_analyses": 0,
                "average_true_ratio": {"agree": 0, "disagree": 0, "neutral": 0},
                "average_bot_percentage": 0,
            }
        )
    return JSONResponse(
        {
            "total_analyses": total,
            "average_true_ratio": {
                "agree": round(sum(a.true_agree for a in analyses) / total, 2),
                "disagree": round(sum(a.true_disagree for a in analyses) / total, 2),
                "neutral": round(sum(a.true_neutral for a in analyses) / total, 2),
            },
            "average_bot_percentage": round(sum(a.bot_percentage for a in analyses) / total, 2),
        }
    )


@app.get("/api/v1/analyses/{analysis_id}")
async def get_analysis(analysis_id: int, db: Session = Depends(get_db)):
    analysis = db.query(Analysis).filter(Analysis.id == analysis_id).one_or_none()
    if not analysis:
        raise HTTPException(status_code=404, detail="Analysis not found")
    return analysis.to_dict()


@app.get("/api/v1/analyses/{analysis_id}/card.png")
async def get_card(analysis_id: int, db: Session = Depends(get_db)):
    analysis = db.query(Analysis).filter(Analysis.id == analysis_id).one_or_none()
    if not analysis or not analysis.card_png:
        raise HTTPException(status_code=404, detail="Card not found")
    return Response(content=analysis.card_png, media_type="image/png")


@app.post("/admin/unlock")
async def admin_unlock(request: Request, admin_token: str = Form(...)):
    cfg = get_settings()
    if not cfg.ADMIN_TOKEN or admin_token != cfg.ADMIN_TOKEN:
        return error_page(request, 401, "Invalid admin token.")
    request.session["admin_ok"] = True
    return RedirectResponse("/dashboard", status_code=303)


@app.post("/admin/drafts/{event_id}/approve")
async def approve_draft(
    event_id: int,
    request: Request,
    db: Session = Depends(get_db),
    _: None = Depends(require_admin),
):
    cfg = get_settings()
    event = db.query(MentionEvent).filter(MentionEvent.id == event_id).one_or_none()
    if not event or not event.analysis_id:
        raise HTTPException(status_code=404, detail="Draft not found")
    if cfg.BOT_DRY_RUN:
        raise HTTPException(status_code=409, detail="BOT_DRY_RUN is true. Disable dry-run before posting.")
    if not bot_write_configured(cfg, db=db):
        raise HTTPException(status_code=503, detail="X write credentials are not configured.")
    analysis = db.query(Analysis).filter(Analysis.id == event.analysis_id).one_or_none()
    if not analysis:
        raise HTTPException(status_code=404, detail="Analysis not found")
    client = XAPIClient(cfg, db=db)
    media_id = client.upload_png(analysis.card_png) if analysis.card_png else None
    reply_id = client.post_reply(analysis.reply_draft, event.mention_tweet_id, media_id=media_id)
    event.reply_tweet_id = reply_id
    event.status = "posted"
    event.dry_run = False
    usage = get_or_create_usage(db)
    usage.replies_posted += 1
    db.commit()
    return RedirectResponse("/dashboard", status_code=303)


@app.post("/admin/drafts/{event_id}/reject")
async def reject_draft(
    event_id: int,
    db: Session = Depends(get_db),
    _: None = Depends(require_admin),
):
    event = db.query(MentionEvent).filter(MentionEvent.id == event_id).one_or_none()
    if not event:
        raise HTTPException(status_code=404, detail="Draft not found")
    event.status = "rejected"
    db.commit()
    return RedirectResponse("/dashboard", status_code=303)


if __name__ == "__main__":
    import uvicorn

    cfg = get_settings()
    uvicorn.run("app.main:app", host=cfg.HOST, port=cfg.PORT, reload=cfg.DEBUG)
