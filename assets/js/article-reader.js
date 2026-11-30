// Article-only implementation of the reading rail and margin-note mechanism.
// Reference: tfrere/research-article-template, commit 5313a101 (CC-BY-4.0).
// Hugo owns heading IDs and the outline; this module only enhances that output.
import { readPosition, activeHeading, fraction, placeNotes } from './article-reader-model.mjs';

const root = document.querySelector('[data-article-reader]');
if (root) initialize(root);

function initialize(root) {
  const content = root.querySelector('[data-article-content]');
  if (!content || root.dataset.readerInitialized) return;
  root.dataset.readerInitialized = 'true';
  const toc = root.querySelector('[data-article-toc]');
  const list = root.querySelector('[data-reader-list]');
  const scroller = root.querySelector('[data-reader-scroll]');
  const mobile = matchMedia('(max-width: 1100px)');
  const margin = matchMedia('(min-width: 1280px)');
  const english = root.dataset.language === 'en';
  const decode = value => { try { return decodeURIComponent(value); } catch (_) { return ''; } };
  const rows = [...(toc?.querySelectorAll('a[href^="#"]') || [])].map(link => {
    const id = decode(link.hash.slice(1));
    const heading = document.getElementById(id);
    return heading && content.contains(heading) ? { id, link, heading, li: link.closest('li') } : null;
  }).filter(Boolean);
  if (toc && !rows.length) toc.hidden = true;
  const customNotes = [...content.querySelectorAll('[data-article-note-ref]')];
  const endnotes = [...content.querySelectorAll('.footnotes > ol > li')];
  const noteReferences = [...content.querySelectorAll('a.footnote-ref')];
  let measured = [], frame = 0, scrollFrame = 0, active, clickLock;
  let observer;

  function outerItem(li) {
    let parent;
    while ((parent = li.parentElement?.closest('li')) && toc.contains(parent)) li = parent;
    return li;
  }
  const sections = rows.filter(row => outerItem(row.li) === row.li);

  function placeMarginNotes() {
    const pairs = customNotes.map(note => ({ note, ref: document.getElementById(note.dataset.articleNoteRef) }));
    const nativePairs = endnotes.map(note => ({ note, ref: noteReferences.find(ref => decode(ref.hash.slice(1)) === note.id) }));
    const valid = pair => pair.ref && content.contains(pair.ref) && pair.ref.getClientRects().length && !pair.ref.closest('details:not([open])');
    const nativeReady = nativePairs.length > 0 && nativePairs.every(valid);
    const enabled = margin.matches && !matchMedia('print').matches;
    content.classList.toggle('native-footnotes-in-margin', enabled && nativeReady);
    [...customNotes, ...endnotes].forEach(note => note.classList.remove('is-margin-note'));
    if (!enabled) {
      content.style.removeProperty('min-height');
      return;
    }
    const linked = pairs.filter(valid).concat(nativeReady ? nativePairs : []).sort((a, b) => a.ref.getBoundingClientRect().top - b.ref.getBoundingClientRect().top);
    if (!linked.length) { content.style.removeProperty('min-height'); return; }
    const base = content.getBoundingClientRect();
    linked.forEach(({ note, ref }) => {
      note.classList.add('is-margin-note');
      if (!note.dataset.noteLabel) note.dataset.noteLabel = ref.textContent.trim();
    });
    const noteColumn = linked[0].note.getBoundingClientRect();
    const obstacles = [...content.querySelectorAll('[data-article-wide]')].map(el => el.getBoundingClientRect())
      .filter(box => box.right > noteColumn.left && box.left < noteColumn.right)
      .map(box => ({ top: box.top - base.top, bottom: box.bottom - base.top }));
    const inputs = linked.map(({ note, ref }) => ({ anchor: ref.getBoundingClientRect().top - base.top, height: note.getBoundingClientRect().height }));
    const positions = placeNotes(inputs, obstacles);
    let bottom = 0;
    linked.forEach(({ note }, index) => {
      note.style.setProperty('--reader-note-top', `${Math.round(positions[index])}px`);
      bottom = Math.max(bottom, positions[index] + inputs[index].height);
    });
    const minimum = `${Math.ceil(bottom)}px`;
    if (content.style.minHeight !== minimum) content.style.minHeight = minimum;
  }

  function update() {
    if (!measured.length || !toc) return;
    const position = readPosition(window.scrollY, window.innerHeight, document.documentElement.scrollHeight);
    let index = activeHeading(measured.map(item => item.top), position);
    if (clickLock && performance.now() < clickLock.until) {
      const locked = measured.findIndex(item => item.row.id === clickLock.id);
      if (locked >= 0) index = locked;
    }
    const current = measured[index].row;
    const changed = active !== current;
    active = current;
    rows.forEach(row => { row.link.removeAttribute('aria-current'); row.li.classList.remove('is-current-path', 'is-read'); });
    current.link.setAttribute('aria-current', 'location');
    let ancestor = current.li;
    while (ancestor && toc.contains(ancestor)) {
      ancestor.classList.add('is-current-path');
      ancestor = ancestor.parentElement?.closest('li');
    }
    const parent = outerItem(current.li);
    const sectionIndex = Math.max(0, sections.findIndex(row => row.li === parent));
    sections.forEach((row, i) => row.li.classList.toggle('is-read', i < sectionIndex));
    rows.forEach(row => {
      if ([...row.li.children].some(child => child.tagName === 'OL')) row.link.setAttribute('aria-expanded', String(row.li.classList.contains('is-current-path') || toc.dataset.expanded === 'true'));
    });
    const base = list.getBoundingClientRect(), box = current.link.getBoundingClientRect();
    const marker = root.querySelector('[data-reader-indicator]');
    if (marker && box.height) { marker.style.transform = `translateY(${box.top - base.top}px)`; marker.style.height = `${box.height}px`; }
    const section = sections[sectionIndex] || current;
    const start = section.heading.getBoundingClientRect().top + window.scrollY;
    const end = sections[sectionIndex + 1] ? sections[sectionIndex + 1].heading.getBoundingClientRect().top + window.scrollY : content.getBoundingClientRect().bottom + window.scrollY;
    const parentBox = parent.getBoundingClientRect();
    const fill = root.querySelector('[data-reader-fill]');
    if (fill) fill.style.height = `${Math.max(0, parentBox.top - base.top + fraction(start, end, position) * parentBox.height)}px`;
    const contentBox = content.getBoundingClientRect();
    const overall = fraction(contentBox.top + window.scrollY, contentBox.bottom + window.scrollY, position);
    const minutes = Math.ceil(Math.max(1, Number(toc.dataset.totalMinutes)) * (1 - overall));
    const time = root.querySelector('[data-reader-time]');
    if (time) time.textContent = overall >= .995 ? (english ? 'Finished' : '已读完') : (english ? `~${minutes} min left` : `约剩 ${minutes} 分钟`);
    if (changed && scroller && box.height && (!mobile.matches || toc.open)) {
      const visible = scroller.getBoundingClientRect();
      if (box.top < visible.top + 16 || box.bottom > visible.bottom - 16) scroller.scrollTop += box.top - visible.top - visible.height / 2 + box.height / 2;
    }
  }

  function measure() {
    frame = 0;
    placeMarginNotes();
    measured = rows.filter(row => row.heading.getClientRects().length && !row.heading.closest('details:not([open])')).map(row => ({ row, top: row.heading.getBoundingClientRect().top + window.scrollY }));
    update();
  }
  function schedule() { if (!frame) frame = requestAnimationFrame(measure); }
  function setMode() { if (toc) toc.open = !mobile.matches; schedule(); }
  root.classList.add('is-enhanced');
  setMode();
  mobile.addEventListener('change', setMode);
  margin.addEventListener('change', schedule);
  root.addEventListener('toggle', schedule, true);

  // Isolate only reader navigation from PaperMod's global fragment handler.
  // The browser still performs the default hash navigation and history entry.
  root.addEventListener('click', event => {
    const link = event.target.closest('a[href^="#"]');
    if (!link || event.ctrlKey || event.metaKey || event.altKey || event.shiftKey || event.button) return;
    if (!(toc?.contains(link) || link.matches('.footnote-ref, .footnote-backref, [data-article-note-link]'))) return;
    const target = document.getElementById(decode(link.hash.slice(1)));
    if (!target || !root.contains(target)) return;
    event.stopImmediatePropagation();
    let parent = target.parentElement;
    while (parent && content.contains(parent)) { if (parent.tagName === 'DETAILS') parent.open = true; parent = parent.parentElement; }
    clickLock = { id: target.id, until: performance.now() + 900 };
    setTimeout(() => {
      if (mobile.matches && toc?.contains(link)) toc.open = false;
      if (!target.hasAttribute('tabindex')) target.setAttribute('tabindex', '-1');
      target.focus({ preventScroll: true }); schedule();
    }, 0);
    setTimeout(() => { clickLock = null; schedule(); }, 900);
  }, true);
  toc?.addEventListener('keydown', event => {
    if (event.key === 'Escape' && mobile.matches && toc.open) { toc.open = false; toc.querySelector('summary').focus(); event.preventDefault(); return; }
    if (!['ArrowDown', 'ArrowUp', 'Home', 'End'].includes(event.key) || !event.target.closest('a')) return;
    const links = rows.map(row => row.link).filter(link => link.getClientRects().length);
    const i = links.indexOf(document.activeElement);
    const next = event.key === 'Home' ? 0 : event.key === 'End' ? links.length - 1 : Math.max(0, Math.min(links.length - 1, i + (event.key === 'ArrowDown' ? 1 : -1)));
    links[next]?.focus(); event.preventDefault(); event.stopPropagation();
  });
  const clearLock = () => { clickLock = null; };
  window.addEventListener('wheel', clearLock, { passive: true });
  window.addEventListener('touchstart', clearLock, { passive: true });
  window.addEventListener('scroll', () => { if (!scrollFrame) scrollFrame = requestAnimationFrame(() => { scrollFrame = 0; update(); }); }, { passive: true });
  window.addEventListener('resize', schedule, { passive: true });
  window.addEventListener('hashchange', schedule);
  window.addEventListener('popstate', () => { clickLock = null; schedule(); });
  window.addEventListener('pageshow', schedule);
  window.addEventListener('beforeprint', () => { [...customNotes, ...endnotes].forEach(note => note.classList.remove('is-margin-note')); content.style.removeProperty('min-height'); });
  window.addEventListener('afterprint', schedule);
  content.addEventListener('load', schedule, true);
  document.fonts?.ready.then(schedule);
  if ('ResizeObserver' in window) {
    observer = new ResizeObserver(schedule); observer.observe(content);
    [...customNotes, ...endnotes].forEach(note => observer.observe(note));
  }
  window.addEventListener('pagehide', event => { if (!event.persisted) { cancelAnimationFrame(frame); cancelAnimationFrame(scrollFrame); observer?.disconnect(); } });
  schedule();
}
