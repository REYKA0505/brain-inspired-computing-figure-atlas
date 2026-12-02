(() => {
  const byId = id => document.getElementById(id);
  const data = window.GALLERY_DATA;
  const notice = byId('notice');
  if (!Array.isArray(data?.figures)) {
    notice.textContent = '未找到本地图例数据。';
    notice.hidden = false;
    return;
  }

  const figures = [...(data.local_figures ?? []), ...data.figures];
  const figuresById = new Map(figures.map(figure => [figure.id, figure]));
  const imageSizes = { ...data.image_sizes, ...data.local_image_sizes };
  const imagePath = figure => `${data.image_prefix ?? ''}${figure.image}`;
  const workKey = figure => (figure.doi || figure.paper).toLowerCase();
  const dialog = byId('detail');
  const resultsTitle = byId('results-title');
  const search = byId('search');
  const type = byId('type');
  const journal = byId('journal');
  const filterPanel = byId('figure-filters');
  const filterSummary = filterPanel.querySelector('summary');
  const activeFilters = byId('active-filters');
  const chipTemplate = byId('filter-chip').content.firstElementChild;
  const sort = byId('sort');
  const pageSizeControl = byId('page-size');
  const pageSizePreference = 'neuro-atlas-page-size';
  const reset = byId('reset');
  const grid = byId('grid');
  const layoutButtons = document.querySelectorAll('.layout-switch button');
  const layoutPreference = 'neuro-atlas-layout';
  const masonryObserver = new ResizeObserver(packMasonry);
  const previousPage = byId('previous-page');
  const nextPage = byId('next-page');
  const previousFigure = byId('previous-figure');
  const nextFigure = byId('next-figure');
  const closeDetail = byId('close-detail');
  const detailBookmark = byId('detail-bookmark');
  const detailTags = byId('detail-tags');
  const cardTemplate = byId('figure-card').content.firstElementChild;
  const bookmarksToggle = byId('bookmarks-toggle');
  const bookmarksKey = 'neuro-atlas-bookmarks';
  const bookmarks = new Set();
  const copyStatus = byId('copy-status');
  const copyTimers = new Map();
  const topicCounts = new Map([['', figures.length]]);
  const topicButtons = new Map();
  let topic = '';
  let bookmarksOnly = false;
  let results = [];
  let page = 1;
  let detailFigure;
  let detailIndex = -1;
  const pageSize = () => pageSizeControl.value === 'all' ? Math.max(results.length, 1) : Number(pageSizeControl.value);

  const searchable = figures.map(figure => ({
    figure,
    text: [
      figure.paper, figure.figure_title, figure.caption, figure.author, figure.journal,
      figure.category, figure.label, figure.id, figure.pmcid, figure.doi, figure.team, figure.version, ...figure.tags,
    ].join(' ').toLocaleLowerCase(),
  }));

  for (const { category } of figures) {
    topicCounts.set(category, (topicCounts.get(category) ?? 0) + 1);
  }
  for (const [name, count] of topicCounts) {
    const button = document.createElement('button');
    button.type = 'button';
    button.className = 'topic-button';
    const label = document.createElement('span');
    label.textContent = name || '全部图例';
    const total = document.createElement('span');
    total.className = 'topic-count';
    total.textContent = count.toLocaleString();
    button.append(label, total);
    button.addEventListener('click', () => {
      topic = name;
      applyFilters();
    });
    topicButtons.set(name, button);
    byId('topic-list').append(button);
  }

  for (const value of new Set(figures.flatMap(figure => figure.tags))) {
    type.add(new Option(value, value));
  }
  for (const value of [...new Set(figures.map(figure => figure.journal))].sort()) {
    journal.add(new Option(value, value));
  }
  byId('figure-count').textContent = figures.length.toLocaleString();
  byId('paper-count').textContent = new Set(figures.map(workKey)).size.toLocaleString();
  byId('snapshot-date').dateTime = data.created;
  byId('snapshot-date').textContent = data.created;

  function galleryUrl() {
    const url = new URL(location.href);
    for (const [key, value] of Object.entries({
      topic, type: type.value, journal: journal.value, q: search.value.trim(),
      sort: sort.value === 'curated' ? '' : sort.value,
      bookmarks: bookmarksOnly ? '1' : '',
      id: detailFigure?.id,
    })) {
      if (value) url.searchParams.set(key, value);
      else url.searchParams.delete(key);
    }
    return url;
  }

  function syncUrl() {
    const url = galleryUrl();
    if (url.href === location.href) return;
    try {
      history.replaceState(history.state, '', url.href);
    } catch {
      // Some browsers restrict history updates on file:// pages.
    }
  }

  function updateDetailNavigation() {
    detailIndex = results.indexOf(detailFigure);
    const position = byId('detail-position');
    position.hidden = detailIndex < 0;
    position.textContent = detailIndex < 0 ? '' : `${detailIndex + 1} / ${results.length}`;
    previousFigure.disabled = detailIndex <= 0;
    nextFigure.disabled = detailIndex < 0 || detailIndex === results.length - 1;
  }

  function showFigure(figure) {
    const focused = document.activeElement;
    const tagHadFocus = detailTags.contains(focused);
    detailFigure = figure;
    clearCopyFeedback();
    byId('detail-label').textContent = `${figure.category} · ${figure.label}`;
    const preview = byId('detail-preview');
    loadPreview(preview, figure);
    byId('detail-image').alt = figure.figure_title;
    preview.href = imagePath(figure);
    byId('detail-title').textContent = figure.figure_title;
    byId('detail-paper').textContent = figure.paper;
    const source = [figure.journal, figure.version].filter(Boolean).join(' ');
    byId('detail-citation').textContent = [figure.author, source, figure.year]
      .filter(Boolean).join(' · ');
    byId('detail-doi').hidden = !figure.doi;
    byId('detail-doi-link').textContent = figure.doi || '';
    setDetailLink('detail-doi-link', figure.doi && (figure.doi_url || `https://doi.org/${figure.doi}`));
    byId('detail-team').textContent = figure.team || '';
    byId('detail-team').hidden = !figure.team;
    byId('detail-rights').textContent = figure.rights_note || '';
    byId('detail-rights').hidden = !figure.rights_note;
    byId('caption-heading').textContent = figure.caption_label || '原始图注';
    byId('detail-caption').textContent = figure.caption;
    byId('paper-link').href = figure.paper_url;
    setDetailLink('original-link', figure.original);
    byId('original-link-label').textContent = figure.original_label || (figure.pdf_crop ? '原图所在页' : '查看原图');
    setDetailLink('license-link', figure.license);
    byId('license-link').textContent = figure.license === 'https://creativecommons.org/licenses/by/4.0/'
      ? '文章许可 · CC BY 4.0' : '文章许可';
    setDetailLink('license-evidence', figure.license_evidence);
    byId('detail-license').hidden = !figure.license && !figure.license_evidence && !figure.rights_note;
    updateBookmarkButton(detailBookmark, figure.id);
    detailTags.replaceChildren(...figure.tags.map(tag => {
      const button = document.createElement('button');
      button.type = 'button';
      button.className = 'detail-tag';
      button.textContent = tag;
      button.addEventListener('click', () => {
        dialog.close();
        detailFigure = undefined;
        type.value = tag;
        applyFilters();
        focusResults();
      });
      return button;
    }));
    detailTags.hidden = figure.tags.length === 0;
    updateDetailNavigation();
    if (!dialog.open) dialog.showModal();
    if (focused.disabled || tagHadFocus) closeDetail.focus();
    dialog.scrollTop = 0;
    syncUrl();
  }

  function setDetailLink(id, url) {
    const link = byId(id);
    link.hidden = !url;
    if (url) link.href = url;
    else link.removeAttribute('href');
  }

  function loadPreview(container, figure) {
    const image = container.querySelector('img');
    const placeholder = container.querySelector('.preview-error');
    image.hidden = false;
    placeholder.hidden = true;
    image.onerror = () => {
      image.hidden = true;
      placeholder.hidden = false;
    };
    image.src = imagePath(figure);
  }

  function setPreviewRatio(card, width, height) {
    const ratio = width / height;
    if (Number.isFinite(ratio) && ratio > 0) {
      card.style.setProperty('--preview-ratio', Math.max(0.82, Math.min(3.2, ratio)));
    }
  }

  function makeCard(figure) {
    const card = cardTemplate.cloneNode(true);
    card.dataset.figureId = figure.id;
    const preview = card.querySelector('.preview');
    const image = preview.querySelector('img');
    const size = imageSizes[figure.image];
    if (size) {
      setPreviewRatio(card, ...size);
    } else {
      image.addEventListener('load', () => setPreviewRatio(card, image.naturalWidth, image.naturalHeight), { once: true });
    }
    preview.setAttribute('aria-label', `查看 ${figure.label}：${figure.figure_title}`);
    preview.addEventListener('click', () => showFigure(figure));
    loadPreview(preview, figure);
    card.querySelector('.card-topic').textContent = figure.category;
    card.querySelector('.card-label').textContent = figure.label;
    const bookmark = card.querySelector('.card-bookmark');
    updateBookmarkButton(bookmark, figure.id);
    bookmark.addEventListener('click', () => {
      toggleBookmark(figure.id);
      if (!card.isConnected) focusResults();
    });
    const title = card.querySelector('.card-title');
    title.textContent = figure.figure_title;
    title.title = figure.figure_title;
    const source = card.querySelector('.card-journal');
    source.textContent = [figure.journal, figure.year, figure.local_only && '本地'].filter(Boolean).join(' · ');
    source.title = source.textContent;
    const link = card.querySelector('.card-source');
    link.href = figure.paper_url;
    link.setAttribute('aria-label', `查看论文：${figure.paper}`);
    return card;
  }

  function packMasonry() {
    if (grid.dataset.layout !== 'masonry') return;
    const style = getComputedStyle(grid);
    const rowHeight = Number.parseFloat(style.gridAutoRows);
    if (!rowHeight) return;
    const gap = Number.parseFloat(style.columnGap);

    // Measure every card before writing spans so grid placement keeps DOM order.
    const spans = Array.from(grid.children, card => Math.ceil((card.getBoundingClientRect().height + gap) / rowHeight));
    spans.forEach((span, index) => grid.children[index].style.setProperty('--masonry-span', span));
  }

  function setLayout(layout) {
    grid.dataset.layout = layout;
    for (const button of layoutButtons) button.setAttribute('aria-pressed', button.dataset.layout === layout);
    packMasonry();
  }

  function renderPage() {
    const size = pageSize();
    const offset = (page - 1) * size;
    const cards = results.slice(offset, offset + size).map(makeCard);
    masonryObserver.disconnect();
    grid.replaceChildren(...cards);
    packMasonry();
    for (const card of cards) masonryObserver.observe(card);
    const pageCount = Math.ceil(results.length / size);
    byId('pager').hidden = pageCount < 2;
    byId('page-count').textContent = `${page} / ${pageCount}`;
    previousPage.disabled = page === 1;
    nextPage.disabled = page >= pageCount;
  }

  function renderActiveFilters() {
    const chips = [type, journal].filter(control => control.value).map(control => {
      const chip = chipTemplate.cloneNode(true);
      const label = control.selectedOptions[0].textContent;
      chip.querySelector('span').textContent = label;
      chip.setAttribute('aria-label', `清除筛选：${label}`);
      chip.addEventListener('click', () => {
        control.value = '';
        applyFilters();
        (activeFilters.firstElementChild || filterSummary).focus();
      });
      return chip;
    });
    activeFilters.replaceChildren(...chips);
    activeFilters.hidden = chips.length === 0;
  }

  function applyFilters({ keepPage = false } = {}) {
    const query = search.value.trim().toLocaleLowerCase();
    const terms = query ? query.split(/\s+/) : [];
    const selectedType = type.value;
    const selectedJournal = journal.value;
    results = searchable.filter(({ figure, text }) => (
      (!topic || figure.category === topic)
      && (!selectedType || figure.tags.includes(selectedType))
      && (!selectedJournal || figure.journal === selectedJournal)
      && (!bookmarksOnly || bookmarks.has(figure.id))
      && terms.every(term => text.includes(term))
    )).map(({ figure }) => figure);
    if (sort.value !== 'curated') {
      const order = sort.value === 'recent' ? -1 : 1;
      results.sort((a, b) => order * (a.year - b.year));
    }

    for (const [name, button] of topicButtons) button.setAttribute('aria-pressed', name === topic);
    resultsTitle.textContent = topic || '全部图例';
    byId('results-count').textContent = `${results.length.toLocaleString()} 张`;
    reset.disabled = !topic && !query && !selectedType && !selectedJournal && !bookmarksOnly && sort.value === 'curated';
    notice.hidden = results.length > 0;
    const bookmarkCount = updateBookmarkCount();
    bookmarksToggle.setAttribute('aria-pressed', bookmarksOnly);
    notice.textContent = bookmarksOnly && !bookmarkCount ? '尚未收藏图例。' : '没有符合当前条件的图例。';
    renderActiveFilters();
    page = keepPage ? Math.min(page, Math.max(1, Math.ceil(results.length / pageSize()))) : 1;
    renderPage();
    if (dialog.open) updateDetailNavigation();
    syncUrl();
  }

  function focusResults() {
    resultsTitle.focus({ preventScroll: true });
    resultsTitle.scrollIntoView({ block: 'start' });
  }

  function changePage(step) {
    page += step;
    renderPage();
    focusResults();
  }

  function updateBookmarkButton(button, id) {
    const pressed = bookmarks.has(id);
    const label = pressed ? '取消收藏' : '收藏图例';
    button.setAttribute('aria-pressed', pressed);
    button.setAttribute('aria-label', label);
    button.title = label;
  }

  function updateBookmarkCount() {
    const count = [...bookmarks].filter(id => figuresById.has(id)).length;
    byId('bookmarks-count').textContent = count.toLocaleString();
    return count;
  }

  function toggleBookmark(id) {
    if (bookmarks.has(id)) bookmarks.delete(id);
    else bookmarks.add(id);
    try {
      localStorage.setItem(bookmarksKey, JSON.stringify([...bookmarks]));
    } catch {
      // Keep session bookmarks available when storage is disabled.
    }
    if (detailFigure?.id === id) updateBookmarkButton(detailBookmark, id);
    if (bookmarksOnly) {
      applyFilters({ keepPage: true });
    } else {
      updateBookmarkCount();
      const card = Array.from(grid.children).find(item => item.dataset.figureId === id);
      if (card) updateBookmarkButton(card.querySelector('.card-bookmark'), id);
    }
  }

  function moveDetail(step) {
    if (detailIndex < 0) return;
    const figure = results[detailIndex + step];
    if (figure) showFigure(figure);
  }

  function citationAuthor(figure) {
    return figure.author === 'See paper' ? '' : figure.author;
  }

  function plainCitation(figure) {
    const authorYear = [citationAuthor(figure), figure.year && '(' + figure.year + ')'].filter(Boolean).join(' ');
    const source = [figure.journal, figure.version].filter(Boolean).join(', ');
    const citation = [authorYear, figure.paper, source].filter(Boolean)
      .map(part => /[.!?]$/.test(part) ? part : part + '.').join(' ');
    const url = figure.doi ? 'https://doi.org/' + figure.doi : figure.paper_url;
    return [citation, url, '(' + figure.label + ')'].filter(Boolean).join(' ');
  }

  const texEscapes = {
    '\\': '\\textbackslash{}', '~': '\\textasciitilde{}', '^': '\\textasciicircum{}',
    '{': '\\{', '}': '\\}', '#': '\\#', '$': '\\$', '%': '\\%', '&': '\\&', '_': '\\_',
  };
  const escapeTex = value => String(value).replace(/[\\~^{}#$%&_]/g, character => texEscapes[character]);
  const escapeIdentifier = value => String(value).replace(/[\\{}]/g, encodeURIComponent);

  function bibtexCitation(figure) {
    const names = (citationAuthor(figure) || '').replace(/\s+et al\.?$/i, ' and others')
      .split(/\s+(?:and|&)\s+|,\s*/).filter(Boolean);
    const author = names.map(name => {
      const escaped = escapeTex(name);
      return /\bConsortium$/i.test(name) ? '{' + escaped + '}' : escaped;
    }).join(' and ');
    const surname = names[0]?.split(/\s+/).at(-1) || 'Figure';
    const stem = surname.normalize('NFKD').replace(/[^a-z0-9]/gi, '') || 'Figure';
    const citekey = [stem + figure.year, figure.id.replace(/[^a-z0-9-]+/gi, '-')].join('-');
    const preprint = /^(arxiv|biorxiv|medrxiv|preprint)\b/i.test(figure.journal);
    const source = preprint ? [figure.journal, figure.version].filter(Boolean).join(', ') : figure.journal;
    const fields = {
      author,
      title: escapeTex(figure.paper),
      [preprint ? 'howpublished' : 'journal']: escapeTex(source),
      year: figure.year,
      doi: figure.doi && escapeIdentifier(figure.doi),
      url: figure.paper_url && escapeIdentifier(figure.paper_url),
      note: escapeTex(figure.label),
    };
    const type = preprint ? 'misc' : 'article';
    const lines = Object.entries(fields).filter(([, value]) => value)
      .map(([field, value]) => '  ' + field + ' = {' + value + '}');
    return '@' + type + '{' + citekey + ',\n' + lines.join(',\n') + '\n}';
  }

  async function copyText(text) {
    try {
      await navigator.clipboard.writeText(text);
      return true;
    } catch {
      if (!dialog.open) return false;
      const focused = document.activeElement;
      const input = document.createElement('textarea');
      input.className = 'copy-input';
      input.value = text;
      input.readOnly = true;
      input.tabIndex = -1;
      dialog.append(input);
      input.select();
      try {
        return document.execCommand('copy');
      } catch {
        return false;
      } finally {
        input.remove();
        focused.focus({ preventScroll: true });
      }
    }
  }

  function clearCopyFeedback() {
    for (const [button, timer] of copyTimers) {
      clearTimeout(timer);
      delete button.dataset.feedback;
    }
    copyTimers.clear();
    copyStatus.textContent = '';
  }

  for (const [id, format] of Object.entries({
    'copy-link': () => galleryUrl().href,
    'copy-citation': plainCitation,
    'copy-bibtex': bibtexCitation,
  })) {
    const button = byId(id);
    button.addEventListener('click', async () => {
      const figure = detailFigure;
      copyStatus.textContent = '';
      const copied = await copyText(format(figure));
      if (!dialog.open || figure !== detailFigure) return;
      const feedback = copied ? '已复制' : '复制失败';
      button.querySelector('.copy-feedback').textContent = feedback;
      button.dataset.feedback = '';
      copyStatus.textContent = feedback;
      clearTimeout(copyTimers.get(button));
      copyTimers.set(button, setTimeout(() => {
        delete button.dataset.feedback;
        copyTimers.delete(button);
      }, 1800));
    });
  }

  search.addEventListener('input', applyFilters);
  for (const control of [type, journal, sort]) control.addEventListener('change', applyFilters);
  pageSizeControl.addEventListener('change', () => {
    page = 1;
    try {
      localStorage.setItem(pageSizePreference, pageSizeControl.value);
    } catch {
      // Storage is optional for offline browsing.
    }
    renderPage();
  });
  bookmarksToggle.addEventListener('click', () => {
    bookmarksOnly = !bookmarksOnly;
    applyFilters();
  });
  detailBookmark.addEventListener('click', () => toggleBookmark(detailFigure.id));
  for (const button of layoutButtons) {
    button.addEventListener('click', () => {
      setLayout(button.dataset.layout);
      try {
        localStorage.setItem(layoutPreference, button.dataset.layout);
      } catch {
        // Storage is optional for offline browsing.
      }
    });
  }
  filterPanel.addEventListener('keydown', event => {
    if (event.key === 'Escape' && filterPanel.open) {
      filterPanel.open = false;
      filterSummary.focus();
    }
  });
  filterPanel.addEventListener('focusout', event => {
    if (event.relatedTarget && !filterPanel.contains(event.relatedTarget)) filterPanel.open = false;
  });
  document.addEventListener('click', event => {
    if (filterPanel.open && !filterPanel.contains(event.target)) filterPanel.open = false;
  });
  reset.addEventListener('click', () => {
    topic = '';
    bookmarksOnly = false;
    search.value = type.value = journal.value = '';
    sort.value = 'curated';
    applyFilters();
    search.focus();
  });
  previousPage.addEventListener('click', () => changePage(-1));
  nextPage.addEventListener('click', () => changePage(1));
  previousFigure.addEventListener('click', () => moveDetail(-1));
  nextFigure.addEventListener('click', () => moveDetail(1));
  closeDetail.addEventListener('click', () => dialog.close());
  dialog.addEventListener('close', () => {
    if (dialog.open) return;
    detailFigure = undefined;
    clearCopyFeedback();
    syncUrl();
    if (document.activeElement === document.body) resultsTitle.focus({ preventScroll: true });
  });
  dialog.addEventListener('click', event => {
    if (event.target === dialog) dialog.close();
  });
  dialog.addEventListener('keydown', event => {
    if (event.key === 'ArrowLeft' || event.key === 'ArrowRight') {
      event.preventDefault();
      moveDetail(event.key === 'ArrowLeft' ? -1 : 1);
    }
  });

  const params = new URLSearchParams(location.search);
  const requestedTopic = params.get('topic');
  if (topicCounts.has(requestedTopic)) topic = requestedTopic;
  search.value = params.get('q') ?? '';
  for (const control of [type, journal, sort]) {
    const requested = params.get(control.id);
    if ([...control.options].some(option => option.value === requested)) control.value = requested;
  }
  bookmarksOnly = ['1', 'true'].includes(params.get('bookmarks'));
  try {
    const saved = localStorage.getItem(pageSizePreference);
    if ([...pageSizeControl.options].some(option => option.value === saved)) pageSizeControl.value = saved;
  } catch {
    // Use the default page size when storage is unavailable.
  }
  try {
    if (localStorage.getItem(layoutPreference) === 'grid') setLayout('grid');
  } catch {
    // Use the default layout when storage is unavailable.
  }
  try {
    const saved = JSON.parse(localStorage.getItem(bookmarksKey));
    if (Array.isArray(saved)) {
      for (const id of saved) {
        if (typeof id === 'string') bookmarks.add(id);
      }
    }
  } catch {
    // Missing or malformed storage leaves an empty collection.
  }
  detailFigure = figuresById.get(params.get('id'));
  applyFilters();
  if (detailFigure) showFigure(detailFigure);
})();
