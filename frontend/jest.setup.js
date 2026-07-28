// Jest setup file
require('@testing-library/jest-dom');

// jsdom has no layout, so it never implemented scrollIntoView. Components that
// keep a transcript pinned to the bottom would throw instead of rendering.
if (!window.HTMLElement.prototype.scrollIntoView) {
  window.HTMLElement.prototype.scrollIntoView = function scrollIntoView() {};
}
