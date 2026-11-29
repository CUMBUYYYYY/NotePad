(() => {
    'use strict';
    const section = document.querySelector('.custom-periods');
    const periodForm = document.querySelector('.period-form');
    if (!section || !periodForm) return;

    const storageKey = 'notepad.periodSelections.' + section.dataset.userId;
    const toggle = document.getElementById('custom-range-btn');
    const form = document.getElementById('custom-range-form');
    const nameInput = document.getElementById('custom-range-name');
    const status = document.getElementById('custom-range-status');
    const list = document.getElementById('saved-periods');
    const fields = ['from_year', 'from_month', 'to_year', 'to_month'];
    let selections = [];

    function report(message) {
        status.textContent = message;
        status.hidden = false;
    }

    function validPeriod(item) {
        return item && typeof item.name === 'string' && item.name.trim().length > 0 &&
            item.name.length <= 60 && fields.every(key => Number.isInteger(item[key])) &&
            item.from_year >= 1 && item.from_year <= 9999 &&
            item.to_year >= 1 && item.to_year <= 9999 &&
            item.from_month >= 1 && item.from_month <= 12 &&
            item.to_month >= 1 && item.to_month <= 12 &&
            item.from_year * 12 + item.from_month <= item.to_year * 12 + item.to_month;
    }

    function persist(next) {
        try {
            localStorage.setItem(storageKey, JSON.stringify(next));
            selections = next;
            render();
            return true;
        } catch {
            report('Не удалось сохранить выборку: разрешите хранение данных сайта в браузере.');
            return false;
        }
    }

    function setEditor(open) {
        form.hidden = !open;
        toggle.setAttribute('aria-expanded', String(open));
        if (open) nameInput.focus();
    }

    function render() {
        list.replaceChildren();
        selections.forEach((item, index) => {
            const row = document.createElement('div');
            row.className = 'saved-period-row';
            const apply = document.createElement('button');
            apply.type = 'button';
            apply.className = 'quick-range saved-period-apply';
            const title = document.createElement('strong');
            title.textContent = item.name;
            const dates = document.createElement('span');
            dates.textContent = String(item.from_month).padStart(2, '0') + '.' + item.from_year +
                ' — ' + String(item.to_month).padStart(2, '0') + '.' + item.to_year;
            apply.append(title, dates);
            apply.addEventListener('click', () => {
                fields.forEach(key => {
                    const select = periodForm.elements.namedItem(key);
                    const value = String(item[key]);
                    if (!Array.from(select.options).some(option => option.value === value)) {
                        select.add(new Option(value, value));
                    }
                    select.value = value;
                });
                periodForm.requestSubmit();
            });
            const remove = document.createElement('button');
            remove.type = 'button';
            remove.className = 'quick-range saved-period-remove';
            remove.textContent = '×';
            remove.setAttribute('aria-label', 'Удалить выборку «' + item.name + '»');
            remove.title = 'Удалить выборку';
            remove.addEventListener('click', () => {
                if (persist(selections.filter((_, savedIndex) => savedIndex !== index))) {
                    report('Выборка удалена.');
                }
            });
            row.append(apply, remove);
            list.append(row);
        });
    }

    try {
        const saved = JSON.parse(localStorage.getItem(storageKey) || '[]');
        if (Array.isArray(saved)) selections = saved.filter(validPeriod).slice(0, 20);
    } catch {
        report('Сохранённые выборки недоступны. Выбор периода вручную продолжает работать.');
    }
    render();
    toggle.addEventListener('click', () => setEditor(form.hidden));
    document.getElementById('custom-range-cancel').addEventListener('click', () => setEditor(false));
    form.addEventListener('submit', event => {
        event.preventDefault();
        const item = { name: nameInput.value.trim() };
        fields.forEach(key => { item[key] = Number(periodForm.elements.namedItem(key).value); });
        if (!validPeriod(item)) {
            report('Введите название и выберите период, в котором «От» не позже «До».');
            return;
        }
        const next = selections.slice();
        const existing = next.findIndex(saved => saved.name.toLowerCase() === item.name.toLowerCase());
        if (existing >= 0) next[existing] = item;
        else if (next.length < 20) next.push(item);
        else {
            report('Можно сохранить до 20 выборок. Удалите ненужную выборку.');
            return;
        }
        if (persist(next)) {
            nameInput.value = '';
            setEditor(false);
            report('Выборка сохранена в этом браузере. Нажмите на неё, чтобы открыть период.');
        }
    });
})();
