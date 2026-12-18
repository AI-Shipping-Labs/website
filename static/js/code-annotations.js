/**
 * Annotated code blocks: link each note to the lines it describes.
 *
 * Pointing at or focusing a note marks its lines, and pointing at an
 * annotated line marks its note. The markup carries the pairing as a shared
 * `data-note` number inside one `.annotated-code` container; this script only
 * toggles the `is-active` class, so the block reads the same without it.
 */
(function () {
  'use strict';

  function setActive(container, note, active) {
    var marked = container.querySelectorAll('[data-note="' + note + '"]');
    for (var i = 0; i < marked.length; i++) {
      marked[i].classList.toggle('is-active', active);
    }
  }

  function owner(event) {
    var target = event.target;
    if (!target || !target.closest) return null;
    var marked = target.closest('[data-note]');
    if (!marked) return null;
    var container = marked.closest('.annotated-code');
    if (!container) return null;
    return { container: container, note: marked.getAttribute('data-note') };
  }

  function bind(type, active) {
    // Capture phase: focus events do not bubble, and one listener on the
    // document also covers lesson bodies swapped in after load.
    document.addEventListener(type, function (event) {
      var hit = owner(event);
      if (hit) setActive(hit.container, hit.note, active);
    }, true);
  }

  bind('mouseover', true);
  bind('mouseout', false);
  bind('focusin', true);
  bind('focusout', false);
})();
