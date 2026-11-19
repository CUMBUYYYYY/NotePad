(function () {
    const root = document.documentElement;
    const saved = localStorage.getItem("notepad-theme") || "light";
    root.dataset.theme = saved;
    window.toggleNotepadTheme = function () {
        const next = root.dataset.theme === "dark" ? "light" : "dark";
        root.dataset.theme = next;
        localStorage.setItem("notepad-theme", next);
        const button = document.getElementById("theme-toggle");
        if (button) button.textContent = next === "dark" ? "Светлая тема" : "Тёмная тема";
    };
    document.addEventListener("DOMContentLoaded", function () {
        const button = document.getElementById("theme-toggle");
        if (button) {
            button.textContent = root.dataset.theme === "dark" ? "Светлая тема" : "Тёмная тема";
            button.addEventListener("click", window.toggleNotepadTheme);
        }
    });
})();
