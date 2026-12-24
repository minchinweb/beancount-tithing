// Copyright (c) 2026 William Minchin
// @ts-check

export default {
  onExtensionPageLoad(ctx) {
    const button = document.getElementById("tithing-update");
    // the page starts with it disabled, as a click before now would be lost
    button?.removeAttribute("disabled");
    button?.addEventListener("click", async () => {
      const message = document.getElementById("tithing-message");
      button.setAttribute("disabled", "");
      try {
        await ctx.api.post("update", {});
        window.location.reload();
      } catch (error) {
        button.removeAttribute("disabled");
        if (message) {
          message.textContent = error instanceof Error ? error.message : String(error);
        }
      }
    });
  },
};
