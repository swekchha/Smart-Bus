// ── Modals ────────────────────────────────────────────
function openModal(id) {
    document.getElementById(id).classList.add('open');
}
function closeModal(id) {
    document.getElementById(id).classList.remove('open');
}

// Close modal on overlay click
document.addEventListener('click', e => {
    if (e.target.classList.contains('modal-overlay')) {
        e.target.classList.remove('open');
    }
});

// Close modal on Escape key
document.addEventListener('keydown', e => {
    if (e.key === 'Escape') {
        document.querySelectorAll('.modal-overlay.open').forEach(m => m.classList.remove('open'));
    }
});

// ── Flash auto-dismiss ────────────────────────────────
setTimeout(() => {
    document.querySelectorAll('.flash').forEach(f => {
        f.style.opacity = '0';
        f.style.transition = 'opacity 0.4s';
        setTimeout(() => f.remove(), 400);
    });
}, 4000);
