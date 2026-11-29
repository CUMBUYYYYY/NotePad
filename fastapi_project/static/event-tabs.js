(() => {
    const tabList = document.querySelector('[data-event-tabs]');
    if (!tabList) return;
    const tabs = Array.from(tabList.querySelectorAll('[role="tab"]'));

    function activate(panelId, focus = false) {
        for (const tab of tabs) {
            const selected = tab.getAttribute('aria-controls') === panelId;
            tab.setAttribute('aria-selected', String(selected));
            tab.tabIndex = selected ? 0 : -1;
            document.getElementById(tab.getAttribute('aria-controls')).hidden = !selected;
            if (selected && focus) tab.focus();
        }
    }

    function panelFromLocation() {
        const target = location.hash.slice(1);
        if (tabs.some(tab => tab.getAttribute('aria-controls') === target)) return target;
        if (location.hash) return 'event-overview';
        return tabList.dataset.defaultTab;
    }

    for (const tab of tabs) {
        tab.addEventListener('click', event => {
            event.preventDefault();
            const panelId = tab.getAttribute('aria-controls');
            activate(panelId);
            history.replaceState(null, '', '#' + panelId);
        });
        tab.addEventListener('keydown', event => {
            let index = tabs.indexOf(tab);
            if (event.key === 'ArrowRight') index = (index + 1) % tabs.length;
            else if (event.key === 'ArrowLeft') index = (index - 1 + tabs.length) % tabs.length;
            else if (event.key === 'Home') index = 0;
            else if (event.key === 'End') index = tabs.length - 1;
            else return;
            event.preventDefault();
            const panelId = tabs[index].getAttribute('aria-controls');
            activate(panelId, true);
            history.replaceState(null, '', '#' + panelId);
        });
    }

    window.addEventListener('hashchange', () => activate(panelFromLocation()));
    activate(panelFromLocation());
})();
