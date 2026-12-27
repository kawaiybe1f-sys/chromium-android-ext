addEventListener('contextmenu', event => {
  const path = event.composedPath();
  const target = path[0];
  const editable = target.isContentEditable ||
      (target.matches?.('input, textarea') && !target.readOnly &&
       !target.disabled);
  if (!editable) {
    return;
  }
  if (path.some(node => node.id === 'console-prompt')) {
    event.stopImmediatePropagation();
    return;
  }
  const child = path[path.indexOf(document.body) - 1];
  const stop = event => event.stopPropagation();
  child?.addEventListener('contextmenu', stop, {once: true});
  setTimeout(() => child?.removeEventListener('contextmenu', stop));
}, true);
