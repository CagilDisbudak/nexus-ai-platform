// Browser-side overlay for the README recordings (e2e/readme-gifs.spec.ts): a visible cursor, click ripples, and a
// numbered caption over the top bar. Playwright injects it with `addInitScript`, so it runs again after every full
// page load and restores its state from sessionStorage.
(() => {
  const KEY = "__demo";
  const read = () => JSON.parse(sessionStorage.getItem(KEY) ?? "{}");
  const write = (patch) => sessionStorage.setItem(KEY, JSON.stringify({ ...read(), ...patch }));

  const install = () => {
    if (document.getElementById("__demo-cursor")) return;
    const style = document.createElement("style");
    style.textContent = `
      #__demo-cursor { position: fixed; top: 0; left: 0; z-index: 2147483647; pointer-events: none; }
      #__demo-cursor svg { filter: drop-shadow(0 2px 3px rgba(0, 0, 0, .55)); }
      .__demo-ripple { position: fixed; width: 40px; height: 40px; margin: -20px 0 0 -20px; border-radius: 50%;
        border: 3px solid #38bdf8; z-index: 2147483646; pointer-events: none;
        animation: __demo-ripple .65s ease-out forwards; }
      @keyframes __demo-ripple { from { transform: scale(.3); opacity: 1 } to { transform: scale(1.5); opacity: 0 } }
      #__demo-caption { position: fixed; left: 50%; top: 6px; transform: translateX(-50%); z-index: 2147483646;
        pointer-events: none; display: flex; gap: 12px; align-items: center; max-width: 92%; white-space: nowrap;
        padding: 8px 22px 8px 9px; border-radius: 12px; background: rgba(8, 11, 20, .96); color: #fff;
        border: 1px solid rgba(56, 189, 248, .6); box-shadow: 0 10px 30px rgba(0, 0, 0, .55);
        font: 600 20px/1.3 Inter, ui-sans-serif, system-ui, sans-serif; }
      #__demo-caption:empty { display: none; }
      #__demo-caption b { flex: none; display: inline-flex; align-items: center; justify-content: center;
        width: 30px; height: 30px; border-radius: 999px; background: #38bdf8; color: #04121c; font-size: 17px; }
    `;
    document.head.appendChild(style);

    const cursor = document.createElement("div");
    cursor.id = "__demo-cursor";
    cursor.innerHTML =
      '<svg width="26" height="26" viewBox="0 0 24 24"><path d="M4 2.5 20 12l-7.2 1.6L9.4 21z" ' +
      'fill="#fff" stroke="#0b1020" stroke-width="1.6" stroke-linejoin="round"/></svg>';
    const caption = document.createElement("div");
    caption.id = "__demo-caption";
    document.body.append(cursor, caption);

    const place = (x, y) => {
      cursor.style.transform = `translate(${x - 4}px, ${y - 3}px)`;
    };
    const saved = read();
    place(saved.x ?? -100, saved.y ?? -100);
    caption.innerHTML = saved.html ?? "";

    document.addEventListener(
      "mousemove",
      (event) => {
        place(event.clientX, event.clientY);
        write({ x: event.clientX, y: event.clientY });
      },
      true,
    );
    document.addEventListener(
      "mousedown",
      (event) => {
        const ripple = document.createElement("div");
        ripple.className = "__demo-ripple";
        ripple.style.left = `${event.clientX}px`;
        ripple.style.top = `${event.clientY}px`;
        document.body.appendChild(ripple);
        setTimeout(() => ripple.remove(), 700);
      },
      true,
    );
  };

  window.__demoCaption = (html) => {
    write({ html });
    const element = document.getElementById("__demo-caption");
    if (element) element.innerHTML = html;
  };

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", install);
  else install();
})();
