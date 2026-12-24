document.addEventListener("DOMContentLoaded", () => {
    document.querySelectorAll(".split i").forEach((segment) => {
        const width = segment.style.width;
        segment.style.width = "0%";
        requestAnimationFrame(() => {
            segment.style.width = width;
            segment.style.transition = "width 0.6s ease";
        });
    });
});
