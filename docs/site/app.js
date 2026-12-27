(() => {
  const $ = id => document.getElementById(id);
  const ticket = $('ticket'), input = $('reply'), quick = $('quick'), canvas = $('fire');
  const receipt = $('receipt'), next = $('next'), chip = $('chip');
  const sendButton = ticket.querySelector('[type=submit]');
  const reduced = () => matchMedia('(prefers-reduced-motion: reduce)').matches;
  const CODES = { 1: 'yes 4e0fe8', 2: 'yes ec1fad' };
  let round = 1, busy = false, spent = false, sent = 0;

  const say = t => { $('log').textContent = t; };
  const stubState = t => { $('stub-state').textContent = t; };
  const mark = id => { const li = $(id); li.classList.add('done'); li.querySelector('.you').hidden = false; };
  const lock = on => { input.disabled = quick.disabled = sendButton.disabled = on; };

  function submit(value) {
    if (busy || spent) return;
    const v = value.trim().toLowerCase().replace(/\s+/g, ' ');
    if (!v) { say('Type ' + CODES[round] + ', or press the blue button.'); return; }
    if (v !== CODES[round]) {
      say(round === 2 && v === CODES[1]
        ? 'That yes is already burned. Still held.'
        : 'one-yes: that is not the code. Still held.');
      input.select();
      return;
    }
    busy = true;
    input.value = v;
    lock(true);
    ticket.classList.add('stamped');
    chip.textContent = 'Approved';
    chip.classList.add('ok');
    say('one-yes: action #' + round + ' approved for one run.');
    mark('m3');
    setTimeout(release, reduced() ? 0 : 700);
  }

  function release() {
    sent += 1;
    $('count').textContent = sent;
    $('stub-count').textContent = 'sent ' + sent;
    say('one-yes: approved action #' + round + ' released, once.');
    mark('m4');
    setTimeout(burn, reduced() ? 0 : 800);
  }

  function burn() {
    if (reduced()) return burned();
    const w = ticket.offsetWidth, h = ticket.offsetHeight, pad = 60, dpr = window.devicePixelRatio || 1;
    canvas.width = w * dpr;
    canvas.height = (h + pad) * dpr;
    const c = canvas.getContext('2d');
    c.scale(dpr, dpr);
    const n = 28;
    const teeth = Array.from({ length: n + 1 }, (_, i) => Math.sin(i * 2.3) * 9 + (Math.random() - .5) * 16);
    const flakes = [];
    let start = null, done = false;
    const finish = () => {
      if (done) return;
      done = true;
      c.clearRect(0, 0, w, h + pad);
      burned();
    };
    const frame = now => {
      if (done) return;
      start ??= now;
      const p = Math.min((now - start) / 1500, 1);
      const eased = p * p * (3 - 2 * p);
      const y = h + 24 - eased * (h + 54);
      const pts = teeth.map((t, i) => [w * i / n, y + t * (1 + .3 * Math.sin(now / 70 + i))]);
      ticket.style.clipPath = 'polygon(0 0,100% 0,' +
        pts.slice().reverse().map(([x, yy]) => x + 'px ' + Math.max(0, yy) + 'px').join(',') + ')';
      c.clearRect(0, 0, w, h + pad);
      for (const [width, color, lift] of [[14, '#0B0D12', 0], [5, '#2349FF', -9]]) {
        c.beginPath();
        pts.forEach(([x, yy], i) => c[i ? 'lineTo' : 'moveTo'](x, yy + pad + lift));
        c.lineWidth = width;
        c.strokeStyle = color;
        c.stroke();
      }
      if (p < .9) for (let k = 0; k < 3; k++) {
        const [x, yy] = pts[Math.floor(Math.random() * pts.length)];
        flakes.push({ x, y: yy + pad, vx: (Math.random() - .5) * .8, vy: -1 - Math.random() * 2, s: 3 + Math.random() * 6, a: 1, b: Math.random() < .5 });
      }
      for (const f of flakes) {
        f.x += f.vx; f.y += f.vy; f.a -= .025;
        if (f.a <= 0) continue;
        c.globalAlpha = f.a;
        c.fillStyle = f.b ? '#2349FF' : '#0B0D12';
        c.fillRect(f.x, f.y, f.s, f.s);
      }
      c.globalAlpha = 1;
      p < 1 ? requestAnimationFrame(frame) : finish();
    };
    requestAnimationFrame(frame);
    setTimeout(finish, 2600); // frames pause in a background tab
  }

  function burned() {
    spent = true;
    busy = false;
    ticket.classList.add('gone');
    ticket.style.clipPath = '';
    $('r-title').textContent = 'Ticket #' + round + ' is burned.';
    $('r-text').textContent = round === 1
      ? 'The command ran once. That yes cannot be used again.'
      : 'It ran again, because you gave a new yes.';
    next.textContent = round === 1 ? 'Run the same command again' : 'Start over';
    receipt.hidden = false;
    next.focus({ preventScroll: true });
    stubState('#' + round + ' burned');
    $('h-end').textContent = round === 1 ? 'You said yes once. It ran once.' : 'Two yeses. Two runs.';
    $('end-text').textContent = 'Messages really sent in this replay: ' + sent + '.';
  }

  function deal(n) {
    round = n;
    spent = busy = false;
    receipt.hidden = true;
    ticket.classList.remove('gone', 'stamped');
    lock(false);
    input.value = '';
    input.placeholder = 'type ' + CODES[n];
    $('code').textContent = quick.textContent = CODES[n];
    $('t-id').textContent = 'one-yes #' + n;
    $('again').hidden = n === 1;
    chip.classList.remove('ok');
    chip.textContent = n === 1 ? 'Waiting for you' : 'Held again';
    stubState('#' + n + ' waiting');
    $('h-end').textContent = 'Your ticket is still waiting.';
    $('end-text').textContent = n === 1 ? 'Nothing was sent. That is the point.' : 'It ran once. The second try is held.';
    quick.focus({ preventScroll: true });
  }

  $('form').addEventListener('submit', e => { e.preventDefault(); submit(input.value); });
  quick.addEventListener('click', () => submit(CODES[round]));
  next.addEventListener('click', () => {
    if (round === 1) {
      deal(2);
      say('agent> python send_report.py. Held: already released. Sent stays at ' + sent + '.');
    } else {
      sent = 0;
      $('count').textContent = 0;
      $('stub-count').textContent = 'sent 0';
      document.querySelectorAll('.moves .done').forEach(li => { li.classList.remove('done'); li.querySelector('.you').hidden = true; });
      deal(1);
      say('agent> python send_report.py. Held.');
    }
  });

  $('copy').addEventListener('click', async () => {
    const code = $('install-cmd');
    let ok = false;
    try { await navigator.clipboard.writeText(code.textContent); ok = true; }
    catch {
      const range = document.createRange();
      range.selectNodeContents(code);
      getSelection().removeAllRanges();
      getSelection().addRange(range);
      try { ok = document.execCommand('copy'); } catch {}
    }
    $('copied').textContent = ok ? 'Copied. Paste it in your terminal.' : 'Selected. Copy it with your keyboard.';
    $('copy').textContent = ok ? 'Copied' : 'Copy';
    setTimeout(() => { $('copy').textContent = 'Copy'; }, 2000);
  });

  // The ticket follows the visitor once the first screen is gone.
  if ('IntersectionObserver' in window) {
    let slotSeen = true, endSeen = false;
    const io = new IntersectionObserver(entries => {
      for (const e of entries) {
        if (e.target.id === 'slot') slotSeen = e.isIntersecting || e.boundingClientRect.top > 0;
        else endSeen = e.isIntersecting;
      }
      $('stub').hidden = slotSeen || endSeen;
    });
    io.observe($('slot'));
    io.observe(document.querySelector('.last'));
  }
})();
