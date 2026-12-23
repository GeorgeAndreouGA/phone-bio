// The time in the drawn status bar (and on the lock screen), like a real phone.
(() => {
  "use strict";
  const tick = () => {
    const time = new Date().toLocaleTimeString("el-GR", { hour: "2-digit", minute: "2-digit", hour12: false });
    for (const node of document.querySelectorAll("#clock, .lock-time")) node.textContent = time;
  };
  tick();
  setInterval(tick, 15000);
})();
