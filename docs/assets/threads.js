// Draws a thread from each marked word of a question to its clause in the SQL.
// A vague word gets a loose end; a request to change data gets a thread that is cut.

const NS = "http://www.w3.org/2000/svg";
const COLOURS = { 1: "#17453b", 2: "#a51c3a", 3: "#b57700", loose: "#b57700", cut: "#a51c3a" };
const panels = [...document.querySelectorAll(".panel")];
const asks = [...document.querySelectorAll(".asks a")];
const still = matchMedia("(prefers-reduced-motion: reduce)");

function line(svg, d, colour, thread, order) {
  const path = document.createElementNS(NS, "path");
  path.setAttribute("d", d);
  path.setAttribute("stroke", colour);
  path.dataset.thread = thread;
  svg.append(path);
  const length = path.getTotalLength();
  path.style.setProperty("--length", length);
  path.style.setProperty("--wait", `${order * 0.16}s`);
}

function draw(panel, animate) {
  panel.querySelector("svg")?.remove();
  const svg = document.createElementNS(NS, "svg");
  svg.setAttribute("aria-hidden", "true");
  svg.classList.toggle("drawing", animate && !still.matches);
  panel.prepend(svg);
  const box = panel.getBoundingClientRect();
  const at = (element, edge) => {
    // A phrase may wrap: hold on to its last line, a clause by its first.
    const rects = element.getClientRects();
    const rect = edge === "bottom" ? rects[rects.length - 1] : rects[0];
    return [rect.left + rect.width / 2 - box.left, rect[edge] - box.top, rect];
  };
  panel.querySelectorAll(".w").forEach((word, order) => {
    const thread = word.dataset.thread;
    const colour = COLOURS[thread];
    word.style.setProperty("--thread", colour);
    const [x, y] = at(word, "bottom");
    if (thread === "loose") {
      const s = `M${x} ${y} C${x - 10} ${y + 60} ${x + 46} ${y + 74} ${x + 26} ${y + 118}
        S${x - 44} ${y + 128} ${x - 22} ${y + 98} S${x + 40} ${y + 122} ${x + 18} ${y + 158}`;
      return line(svg, s, colour, thread, order);
    }
    if (thread === "cut") {
      const [tx, ty] = at(panel.querySelector(".reply"), "top");
      const middle = y + 78;
      line(svg, `M${x} ${y} C${x} ${y + 40} ${x + 6} ${y + 50} ${x} ${middle}`, colour, thread, 0);
      for (const spread of [-9, -3, 4, 10]) {
        line(svg, `M${x} ${middle} q${spread / 3} 7 ${spread} 13`, colour, thread, 3);
        line(svg, `M${x} ${middle + 48} q${spread / 3} -7 ${spread} -13`, colour, thread, 3);
      }
      return line(svg, `M${x} ${middle + 48} C${x} ${ty - 10} ${tx} ${ty - 40} ${tx} ${ty - 6}`, colour, thread, 0);
    }
    const clause = panel.querySelector(`.c[data-thread="${thread}"]`);
    clause.style.setProperty("--thread", colour);
    const [tx, ty] = at(clause, "top");
    const sag = (ty - y) * 0.55;
    line(svg, `M${x} ${y} C${x} ${y + sag} ${tx} ${ty - sag} ${tx} ${ty}`, colour, thread, order);
  });
}

let shown = 0;
function show(index, animate = true) {
  shown = index;
  panels.forEach((panel, i) => (panel.hidden = i !== index));
  asks.forEach((link, i) => (i === index ? link.setAttribute("aria-current", "true") : link.removeAttribute("aria-current")));
  draw(panels[index], animate);
}

asks.forEach((link, i) =>
  link.addEventListener("click", (event) => {
    event.preventDefault();
    history.replaceState(null, "", link.hash);
    show(i);
    const top = panels[i].getBoundingClientRect().top;
    if (top < 0) scrollBy({ top: top - 16, behavior: still.matches ? "auto" : "smooth" });
  }),
);
for (const panel of panels) {
  const mark = (event, on) => {
    const thread = event.target.closest?.("[data-thread]")?.dataset.thread;
    if (!thread) return;
    panel.classList.toggle("following", on);
    panel.querySelectorAll(`[data-thread="${thread}"]`).forEach((e) => e.classList.toggle("on", on));
  };
  panel.addEventListener("pointerover", (event) => mark(event, true));
  panel.addEventListener("pointerout", (event) => mark(event, false));
}

await document.fonts.ready;
show(Math.max(0, panels.findIndex((panel) => `#${panel.id}` === location.hash)));
new ResizeObserver(() => draw(panels[shown], false)).observe(document.querySelector(".loom"));
