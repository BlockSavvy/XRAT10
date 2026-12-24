def test_health(client):
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json()["handle"] == "@AskXRatio"
    assert response.json()["dry_run"] is True


def test_home_and_demo_flow(client):
    home = client.get("/")
    assert home.status_code == 200
    assert "Demo Analysis" in home.text

    demo = client.post("/demo", follow_redirects=True)
    assert demo.status_code == 200
    assert "True Opinion Ratio" in demo.text
    assert "Demo analysis" in demo.text

    history = client.get("/past_analyses")
    assert history.status_code == 200
    assert "Past analyses" in history.text

    dashboard = client.get("/dashboard")
    assert dashboard.status_code == 200
    assert "Mention draft queue" in dashboard.text


def test_card_png_route(client):
    demo = client.post("/demo", follow_redirects=False)
    assert demo.status_code == 303
    analysis_id = demo.headers["location"].rstrip("/").split("/")[-1]
    card = client.get(f"/api/v1/analyses/{analysis_id}/card.png")
    assert card.status_code == 200
    assert card.headers["content-type"] == "image/png"
    assert card.content.startswith(b"\x89PNG")


def test_analyze_rejects_invalid_input(client):
    response = client.post("/analyze", data={"post": "nope"})
    assert response.status_code == 400
    assert "Paste a full X post URL" in response.text


def test_analyze_without_x_keys_explains_demo(client):
    response = client.post("/analyze", data={"post": "https://x.com/foo/status/12345678901"})
    assert response.status_code == 503
    assert "Demo Analysis" in response.text


def test_stats_endpoint(client):
    client.post("/demo")
    stats = client.get("/api/v1/stats")
    assert stats.status_code == 200
    body = stats.json()
    assert body["total_analyses"] >= 1
    assert "average_true_ratio" in body


def test_admin_approve_requires_token(client):
    response = client.post("/admin/drafts/1/approve")
    assert response.status_code in {401, 404, 503}
