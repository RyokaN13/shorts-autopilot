// Подсказки к графикам и календарю: элементы с data-tip, наведение и фокус с клавиатуры.
// Первая строка подсказки — значение (крупно), остальные — пояснение. Текст вставляется
// через textContent: названия роликов — данные пользователя, не разметка.
(function () {
  const tip = document.getElementById("tip");
  if (!tip) return;

  function show(el, x, y) {
    const lines = el.getAttribute("data-tip").split("\n");
    tip.replaceChildren();
    const head = document.createElement("strong");
    head.textContent = lines[lines.length - 1];
    tip.append(head, lines.slice(0, -1).join("\n"));
    tip.hidden = false;
    const r = tip.getBoundingClientRect();
    const left = Math.min(x + 14, window.innerWidth - r.width - 8);
    const top = y - r.height - 12 < 8 ? y + 18 : y - r.height - 12;
    tip.style.left = left + "px";
    tip.style.top = top + "px";
  }

  document.addEventListener("pointermove", (e) => {
    const el = e.target.closest("[data-tip]");
    if (el) show(el, e.clientX, e.clientY);
    else tip.hidden = true;
  });
  document.addEventListener("focusin", (e) => {
    const el = e.target.closest("[data-tip]");
    if (!el) return;
    const r = el.getBoundingClientRect();
    show(el, r.left + r.width / 2, r.top);
  });
  document.addEventListener("focusout", () => { tip.hidden = true; });
  document.addEventListener("scroll", () => { tip.hidden = true; }, true);
})();
