const html = document.documentElement;
const menu = document.querySelector<HTMLButtonElement>("#menu")!;
const nav = document.querySelector("nav")!;
function setMenu(open: boolean) {
  menu.setAttribute("aria-expanded", String(open));
  nav.classList.toggle("open", open);
}

menu.addEventListener("click", () => {
  const open = !nav.classList.contains("open");
  setMenu(open);
  if (open) nav.querySelector("a")?.focus();
});
document.addEventListener("click", event => {
  if (!menu.contains(event.target as Node)) setMenu(false);
});
document.addEventListener("keydown", event => {
  if (event.key === "Escape" && nav.classList.contains("open")) {
    setMenu(false);
    menu.focus();
  }
});

document.querySelector("#scheme")!.addEventListener("click", () => {
  const next = html.dataset.theme === "dark" ? "light" : "dark";
  html.dataset.theme = next;
  try { localStorage.setItem("starlight-theme", next); } catch {}
});

const feedback = document.querySelector<HTMLElement>("#feedback")!;
let timer: number;
document.querySelectorAll<HTMLButtonElement>("[data-copy]").forEach(button => {
  button.addEventListener("click", async () => {
    try {
      await navigator.clipboard.writeText(button.dataset.copy!);
      feedback.textContent = feedback.dataset.done!;
      button.classList.add("copied");
      window.setTimeout(() => button.classList.remove("copied"), 1400);
    } catch {
      const range = document.createRange();
      range.selectNodeContents(button.previousElementSibling!);
      const selection = window.getSelection();
      selection?.removeAllRanges();
      selection?.addRange(range);
      feedback.textContent = feedback.dataset.failed!;
    }
    clearTimeout(timer);
    timer = window.setTimeout(() => feedback.textContent = "", 2400);
  });
});

html.classList.add("home-ready");
