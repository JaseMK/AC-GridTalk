// GridTalk website: everything here is an enhancement; every page works without it.
(() => {
    // The overlay replica: a loop of radio chatter, timed like a real race channel.
    // Each line is [who, starts at (ms), lasts (ms)]. People sometimes talk over each other.
    const CHATTER = [
        ['Marco', 0, 1900],
        ['Sam', 2400, 1100],
        ['Marco', 3700, 700],
        ['Priya', 5200, 2100],
        ['Alex', 6800, 900],
        ['Tom', 8900, 1300],
        ['Sam', 10500, 600],
        ['Jordan', 11600, 1500],
    ];
    const LOOP_MS = 14000;
    const overlay = document.querySelector('[data-overlay]');
    const reduceMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches;

    if (overlay && !reduceMotion) {
        const rows = new Map([...overlay.querySelectorAll('[data-who]')].map((row) => [row.dataset.who, row]));
        const start = performance.now();
        const tick = (now) => {
            const t = (now - start) % LOOP_MS;
            const talking = new Set(CHATTER.filter(([, at, length]) => t >= at && t < at + length).map(([who]) => who));
            rows.forEach((row, who) => row.classList.toggle('is-talking', talking.has(who)));
            requestAnimationFrame(tick);
        };
        requestAnimationFrame(tick);
    }

    // "Which TeamSpeak do you use?": remember the answer for next time.
    const KEY = 'gridtalk-teamspeak';
    const choices = document.querySelectorAll('input[name="teamspeak"]');
    try {
        const saved = localStorage.getItem(KEY);
        choices.forEach((input) => { input.checked = input.value === saved; });
    } catch (e) { /* storage unavailable: start with nothing chosen */ }
    choices.forEach((input) => input.addEventListener('change', () => {
        try { localStorage.setItem(KEY, input.value); } catch (e) { /* ignore */ }
    }));

    // Screenshots open full size in a pop-up window. Without JavaScript the links open the image itself.
    const modalElement = document.getElementById('shot-modal');
    if (modalElement && window.bootstrap) {
        const modal = new window.bootstrap.Modal(modalElement);
        const image = modalElement.querySelector('.modal-body img');
        const title = modalElement.querySelector('.modal-title');
        const original = modalElement.querySelector('[data-shot-original]');
        original.target = '_blank';
        original.rel = 'noopener';
        document.querySelectorAll('a[data-shot]').forEach((link) => {
            link.addEventListener('click', (event) => {
                event.preventDefault();
                const thumbnail = link.querySelector('img');
                image.src = link.href;
                image.alt = thumbnail ? thumbnail.alt : '';
                title.textContent = link.dataset.title || 'Screenshot';
                original.href = link.href;
                modal.show();
            });
        });
        modalElement.addEventListener('hidden.bs.modal', () => image.removeAttribute('src'));
    }

    // Copy buttons on code samples.
    if (navigator.clipboard) {
        document.querySelectorAll('pre').forEach((pre) => {
            const button = document.createElement('button');
            button.type = 'button';
            button.className = 'btn btn-sm btn-outline-secondary copy-code';
            button.textContent = 'Copy';
            button.addEventListener('click', async () => {
                try {
                    await navigator.clipboard.writeText(pre.querySelector('code').textContent);
                    button.textContent = 'Copied';
                } catch (e) {
                    button.textContent = 'Couldn’t copy';
                }
                setTimeout(() => { button.textContent = 'Copy'; }, 2000);
            });
            pre.append(button);
        });
    }
})();
