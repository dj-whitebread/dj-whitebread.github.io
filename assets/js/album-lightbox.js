(() => {
  const dialog = document.querySelector('dialog.lightbox');
  const links = Array.from(document.querySelectorAll('.album-gallery a.album-thumb'));
  if (!dialog || !links.length || typeof dialog.showModal !== 'function') return;

  const img = dialog.querySelector('.lightbox-img');
  const caption = dialog.querySelector('.lightbox-caption');
  let current = 0;

  const preload = (i) => {
    const link = links[(i + links.length) % links.length];
    if (link) new Image().src = link.href;
  };

  const show = (i) => {
    current = (i + links.length) % links.length;
    const link = links[current];
    const thumb = link.querySelector('img');
    img.src = link.href;
    img.width = link.dataset.width;
    img.height = link.dataset.height;
    img.alt = thumb ? thumb.alt : '';
    const parts = [link.dataset.caption, `${current + 1} / ${links.length}`].filter(Boolean);
    caption.textContent = parts.join('  ·  ');
    preload(current + 1);
    preload(current - 1);
  };

  links.forEach((link, i) => {
    link.addEventListener('click', (e) => {
      if (e.metaKey || e.ctrlKey || e.shiftKey || e.button !== 0) return;
      e.preventDefault();
      show(i);
      dialog.showModal();
    });
  });

  dialog.addEventListener('click', (e) => {
    const action = e.target.closest('[data-action]')?.dataset.action;
    if (action === 'close') dialog.close();
    else if (action === 'prev') show(current - 1);
    else if (action === 'next') show(current + 1);
    else if (e.target === dialog || e.target.classList.contains('lightbox-figure')) dialog.close();
  });

  dialog.addEventListener('keydown', (e) => {
    if (e.key === 'ArrowLeft') { e.preventDefault(); show(current - 1); }
    else if (e.key === 'ArrowRight') { e.preventDefault(); show(current + 1); }
  });

  dialog.addEventListener('close', () => {
    links[current].focus();
    img.removeAttribute('src');
  });

  let touchX = null;
  dialog.addEventListener('touchstart', (e) => { touchX = e.touches[0].clientX; }, { passive: true });
  dialog.addEventListener('touchend', (e) => {
    if (touchX === null) return;
    const dx = e.changedTouches[0].clientX - touchX;
    touchX = null;
    if (Math.abs(dx) > 50) show(dx < 0 ? current + 1 : current - 1);
  });
})();
