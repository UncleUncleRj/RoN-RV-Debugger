// The demo page's ?open=menu|battle|ctw: once the page has started, opens the Start new game menu or one of its
// setup windows.
(function () {
  const open = new URLSearchParams(location.search).get('open');
  if (!open) return;
  setTimeout(() => {
    const b = document.getElementById('newBtn');
    b.disabled = false;
    b.click();
    if (open !== 'menu') document.querySelector('[data-new="' + open + '"]').click();
  }, 1200);
})();
