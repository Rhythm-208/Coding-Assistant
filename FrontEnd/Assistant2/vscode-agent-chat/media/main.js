// @ts-nocheck
(function () {
  const vscode = acquireVsCodeApi();

  const chatLog = document.getElementById('chat-log');
  const input = document.getElementById('message-input');
  const sendBtn = document.getElementById('send-btn');
  const newSessionBtn = document.getElementById('new-session-btn');

  let busy = false;
  let closeReview = null; // disables the buttons of the review currently on screen

  // ── DOM helpers ────────────────────────────────────────────────────
  function el(tag, className, text) {
    const node = document.createElement(tag);
    if (className) { node.className = className; }
    if (text !== undefined) { node.textContent = text; }
    return node;
  }

  function button(className, label, onClick) {
    const node = el('button', className, label);
    node.addEventListener('click', onClick);
    return node;
  }

  // ── Minimal markdown: ``` fences, `code` and **bold** ──────────────
  // Builds nodes with textContent, never innerHTML: replies contain
  // source code, which must show up as text and not be parsed as HTML.
  function appendMarkdown(parent, text) {
    text.split(/```[^\n`]*\n([\s\S]*?)\n?```/).forEach((part, i) => {
      if (i % 2) {
        parent.appendChild(el('pre', 'code-block', part));
        return;
      }
      for (const token of part.split(/(`[^`\n]+`|\*\*.+?\*\*)/)) {
        if (/^`[^`\n]+`$/.test(token)) {
          parent.appendChild(el('code', '', token.slice(1, -1)));
        } else if (/^\*\*.+\*\*$/.test(token)) {
          parent.appendChild(el('strong', '', token.slice(2, -2)));
        } else if (token) {
          parent.appendChild(document.createTextNode(token));
        }
      }
    });
  }

  function addToLog(node) {
    chatLog.appendChild(node);
    chatLog.scrollTop = chatLog.scrollHeight;
  }

  // ── Sending ────────────────────────────────────────────────────────
  // `shown` is what appears in the log; null when a review already shows the choice.
  function submit(message, shown) {
    if (busy) { return false; }
    if (closeReview) { closeReview(); closeReview = null; }
    if (shown !== null) { addToLog(el('div', 'msg user', shown)); }
    setBusy(true);
    vscode.postMessage({ type: 'userMessage', value: message });
    return true;
  }

  function setBusy(value) {
    busy = value;
    sendBtn.disabled = value;
    document.getElementById('thinking')?.remove();
    if (value) {
      const node = el('div', 'msg agent thinking', 'Working… larger changes can take a few minutes.');
      node.id = 'thinking';
      addToLog(node);
    }
  }

  // ── Plan review ────────────────────────────────────────────────────
  function renderPlan(plan) {
    const root = el('div');
    if (plan.diagnosis) { appendMarkdown(root, plan.diagnosis); }

    const list = el('ol', 'plan-steps');
    for (const step of plan.changes_to_make || []) {
      const item = el('li');
      item.appendChild(el('code', '', step.display_path || step.file));
      if (step.action === 'create') { item.appendChild(el('span', 'diff-file-badge pending', 'new')); }
      const text = el('div');
      appendMarkdown(text, step.instruction);
      item.appendChild(text);
      list.appendChild(item);
    }
    root.appendChild(list);

    const actions = el('div', 'review-actions');
    const finish = (reply, label, kind) => {
      if (submit(reply, null)) { root.appendChild(el('div', `diff-submitted-banner ${kind}`, label)); }
    };
    actions.appendChild(button('diff-bulk-btn accept-all', 'Approve plan', () => finish('y', 'Plan approved', 'success')));
    actions.appendChild(button('diff-bulk-btn decline-all', 'Cancel', () => finish('n', 'Plan cancelled', 'declined-banner')));
    root.appendChild(actions);

    const hint = el('div', 'hint', 'Or type below what to change about the plan.');
    root.appendChild(hint);

    closeReview = () => { actions.remove(); hint.remove(); };
    return root;
  }

  // ── Diff review ────────────────────────────────────────────────────
  function renderHunks(hunks) {
    const container = el('div', 'diff-content');
    const addLine = (type, num, text) => {
      const line = el('div', `diff-line ${type}`);
      line.appendChild(el('span', 'diff-line-num', num));
      line.appendChild(el('span', 'diff-line-text', text));
      container.appendChild(line);
    };
    for (const h of hunks) {
      addLine('hunk-header', '', `@@ -${h.old_start},${h.old_count} +${h.new_start},${h.new_count} @@`);
      let oldNum = h.old_start;
      let newNum = h.new_start;
      for (const { type, content } of h.lines) {
        if (type === 'add') { addLine('added', newNum++, '+' + content); }
        else if (type === 'remove') { addLine('removed', oldNum++, '-' + content); }
        else { addLine('context', newNum++, ' ' + content); oldNum++; }
      }
    }
    return container;
  }

  function renderFileCard(file, onChange) {
    const state = { file: file.file, accepted: null };
    const card = el('div', 'diff-file-card');

    const count = (type) => file.hunks.reduce((n, h) => n + h.lines.filter((l) => l.type === type).length, 0);
    const header = el('div', 'diff-file-header');
    const chevron = el('span', 'diff-file-chevron', '▼');
    const name = el('span', 'diff-file-name', file.display_path);
    name.title = file.file;
    const stats = el('span', 'diff-stats');
    stats.appendChild(el('span', 'additions', `+${count('add')}`));
    stats.appendChild(el('span', 'deletions', `−${count('remove')}`));
    const badge = el('span', 'diff-file-badge pending', file.is_new ? 'new' : 'pending');
    header.append(chevron, name, stats, badge);

    const body = el('div', 'diff-file-body');
    body.appendChild(renderHunks(file.hunks));

    const actions = el('div', 'diff-file-actions');
    const acceptBtn = button('diff-action-btn accept', 'Accept', () => state.set(true));
    const declineBtn = button('diff-action-btn decline', 'Decline', () => state.set(false));
    const openBtn = button('diff-action-btn', 'Open in editor', () =>
      vscode.postMessage({ type: 'openDiff', value: file.file }));
    actions.append(acceptBtn, declineBtn, openBtn);
    body.appendChild(actions);

    header.addEventListener('click', () => {
      body.classList.toggle('collapsed');
      chevron.classList.toggle('collapsed');
    });

    state.set = (accepted) => {
      const word = accepted ? 'accepted' : 'declined';
      state.accepted = accepted;
      card.className = `diff-file-card ${word}`;
      badge.className = `diff-file-badge ${word}-badge`;
      badge.textContent = word;
      acceptBtn.disabled = accepted;
      declineBtn.disabled = !accepted;
      onChange();
    };
    state.close = () => actions.remove();

    card.append(header, body);
    state.card = card;
    return state;
  }

  function renderDiffReview(review) {
    const root = el('div');
    appendMarkdown(root, review.message || '');

    const cards = review.files.map((f) => renderFileCard(f, () => {
      submitBtn.disabled = cards.some((c) => c.accepted === null);
    }));

    const finish = () => {
      const accepted = cards.filter((c) => c.accepted).map((c) => c.file);
      const declined = cards.filter((c) => !c.accepted).map((c) => c.file);
      if (submit(JSON.stringify({ accepted_files: accepted, declined_files: declined }), null)) {
        root.appendChild(el(
          'div',
          `diff-submitted-banner ${accepted.length ? 'success' : 'declined-banner'}`,
          `${accepted.length} accepted, ${declined.length} declined`
        ));
      }
    };
    const finishAll = (value) => { cards.forEach((c) => c.set(value)); finish(); };

    const bulk = el('div', 'diff-bulk-actions');
    bulk.appendChild(button('diff-bulk-btn accept-all', 'Accept all', () => finishAll(true)));
    bulk.appendChild(button('diff-bulk-btn decline-all', 'Decline all', () => finishAll(false)));

    // Only useful for a mixed decision, and only once every file has one.
    const submitBtn = button('diff-bulk-btn accept-all submit-selections', 'Submit selections', finish);
    submitBtn.disabled = true;

    const container = el('div', 'diff-review-container');
    container.append(bulk, ...cards.map((c) => c.card), submitBtn);
    root.appendChild(container);

    closeReview = () => {
      bulk.remove();
      submitBtn.remove();
      cards.forEach((c) => c.close());
    };
    return root;
  }

  // ── Incoming messages ──────────────────────────────────────────────
  function showReply({ response, interrupt }) {
    const node = el('div', 'msg agent');
    if (interrupt?.type === 'plan_review') {
      node.appendChild(renderPlan(interrupt));
    } else if (interrupt?.type === 'diff_review') {
      // An unclear answer is explained in `response`, but the review stays open.
      if (!response.startsWith(interrupt.message)) {
        appendMarkdown(node, response);
        node.appendChild(document.createTextNode('\n\n'));
      }
      node.appendChild(renderDiffReview(interrupt));
    } else {
      appendMarkdown(node, response);
    }
    addToLog(node);
  }

  window.addEventListener('message', (event) => {
    const { type, value } = event.data;
    switch (type) {
      case 'agentMessage':
        setBusy(false);
        showReply(value);
        break;
      case 'agentThinking':
        setBusy(value);
        break;
      case 'sessionReset':
        closeReview = null;
        chatLog.textContent = '';
        setBusy(false);
        addToLog(el('div', 'msg agent', 'Started a new session.'));
        break;
    }
  });

  // ── Input ──────────────────────────────────────────────────────────
  function send() {
    const text = input.value.trim();
    if (text && submit(text, text)) { input.value = ''; }
  }

  sendBtn.addEventListener('click', send);
  newSessionBtn.addEventListener('click', () => vscode.postMessage({ type: 'newSession' }));
  input.addEventListener('keydown', (e) => {
    // isComposing: Enter that confirms an IME suggestion isn't "send"
    if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) {
      e.preventDefault();
      send();
    }
  });
})();
