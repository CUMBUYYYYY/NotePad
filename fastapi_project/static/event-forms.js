document.querySelectorAll('[data-repeat-select]').forEach(select => {
    const field = select.closest('details').querySelector('[data-repeat-count]');
    const count = field.querySelector('input');
    function update() {
        const repeated = select.value !== 'none';
        field.hidden = !repeated;
        count.disabled = !repeated;
        count.required = repeated;
    }
    select.addEventListener('change', update);
    update();
});
