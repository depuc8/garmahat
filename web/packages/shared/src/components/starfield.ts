const size = 768;

// A fixed seed keeps the same sky across remounts. A repeated tile also
// covers resizes without a resize listener or a render loop.
export function stars() {
  let seed = 731;
  function random() {
    seed = (Math.imul(1664525, seed) + 1013904223) >>> 0;
    return seed / 2 ** 32;
  }

  return Array.from({ length: 640 }, () => {
    const intensity = random() ** 4;
    return {
      x: random() * size,
      y: random() * size,
      radius: 0.45 + random() * 0.35 + intensity * 0.6,
      opacity: 0.3 + intensity * 0.7,
    };
  });
}

export function starfieldBackground() {
  const tile = document.createElement("canvas");
  tile.width = tile.height = size * 2;
  const ctx = tile.getContext("2d");
  if (!ctx) return "#050914";
  ctx.scale(2, 2);
  ctx.fillStyle = "#dceaff";
  ctx.shadowColor = "#90bcff";
  for (const { x, y, radius, opacity } of stars()) {
    ctx.globalAlpha = opacity;
    ctx.shadowBlur = opacity > 0.85 ? 6 : 0;
    ctx.beginPath();
    ctx.arc(x, y, radius, 0, 2 * Math.PI);
    ctx.fill();
  }
  return `#050914 url(${tile.toDataURL()}) 0 0 / ${size}px repeat`;
}
