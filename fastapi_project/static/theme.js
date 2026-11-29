(function () {
    const root = document.documentElement;
    let saved = "light";
    try { saved = localStorage.getItem("notepad-theme") || "light"; } catch (_) {}
    root.dataset.theme = saved === "dark" ? "dark" : "light";
    function syncSwitch() {
        const button = document.getElementById("theme-toggle");
        if (!button) return;
        const dark = root.dataset.theme === "dark";
        button.setAttribute("aria-checked", String(dark));
        button.title = dark ? "Включить светлую тему" : "Включить тёмную тему";
    }
    window.toggleNotepadTheme = function () {
        const next = root.dataset.theme === "dark" ? "light" : "dark";
        root.dataset.theme = next;
        try { localStorage.setItem("notepad-theme", next); } catch (_) {}
        syncSwitch();
    };
    document.addEventListener("DOMContentLoaded", function () {
        const button = document.getElementById("theme-toggle");
        if (button) {
            syncSwitch();
            button.addEventListener("click", window.toggleNotepadTheme);
        }
    });
    window.addEventListener("storage", function (event) {
        if (event.key !== "notepad-theme") return;
        root.dataset.theme = event.newValue === "dark" ? "dark" : "light";
        syncSwitch();
    });
})();
