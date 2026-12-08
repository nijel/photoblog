const menuToggle = document.querySelector(".menu-toggle");
const siteNavigation = menuToggle.closest("nav");

menuToggle.hidden = false;
menuToggle.addEventListener("click", () => {
  const expanded = menuToggle.getAttribute("aria-expanded") === "true";
  menuToggle.setAttribute("aria-expanded", String(!expanded));
});

siteNavigation.addEventListener("keydown", (event) => {
  if (
    event.key === "Escape" &&
    menuToggle.getAttribute("aria-expanded") === "true" &&
    menuToggle.getClientRects().length
  ) {
    event.preventDefault();
    menuToggle.setAttribute("aria-expanded", "false");
    menuToggle.focus();
  }
});
