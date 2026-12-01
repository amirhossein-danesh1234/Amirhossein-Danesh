export const SCREENSHOT_SIZES = [5, 10, 15];
const NORMAL_SIDE = 720;
const GRID_ORIGIN = 150;
const GRID_SIDE = 540;
const GLYPH_WIDTH = 14;
const GLYPH_HEIGHT = 20;
let digitTemplates;

async function readImagePixels(file) {
  const bitmap = await createImageBitmap(file);
  try {
    const scale = Math.min(1, 1900 / Math.max(bitmap.width, bitmap.height));
    const canvas = document.createElement("canvas");
    canvas.width = Math.max(1, Math.round(bitmap.width * scale));
    canvas.height = Math.max(1, Math.round(bitmap.height * scale));
    const context = canvas.getContext("2d", { willReadFrequently: true });
    context.fillStyle = "#fff";
    context.fillRect(0, 0, canvas.width, canvas.height);
    context.drawImage(bitmap, 0, 0, canvas.width, canvas.height);
    return grayscale(context.getImageData(0, 0, canvas.width, canvas.height));
  } finally {
    bitmap.close();
  }
}

function grayscale({ width, height, data }) {
  const pixels = new Uint8Array(width * height);
  const ice = new Uint8Array(pixels.length);
  for (let i = 0; i < pixels.length; i += 1) {
    const [red, green, blue] = [data[i * 4], data[i * 4 + 1], data[i * 4 + 2]];
    ice[i] = Number(red > 75 && green - red >= 20 && blue - red >= 17 && blue <= green + 20);
    pixels[i] = (54 * data[i * 4] + 183 * data[i * 4 + 1] + 19 * data[i * 4 + 2]) >> 8;
  }
  return { width, height, pixels, ice };
}

function darkComponents(image, threshold, area = { x: 0, y: 0, width: image.width, height: image.height }) {
  const { x, y, width, height } = area;
  const mask = new Uint8Array(width * height);
  const queue = new Int32Array(mask.length);
  for (let row = 0; row < height; row += 1) {
    for (let col = 0; col < width; col += 1) {
      mask[row * width + col] = Number(image.pixels[(y + row) * image.width + x + col] < threshold);
    }
  }

  const boxes = [];
  for (let index = 0; index < mask.length; index += 1) {
    if (!mask[index]) continue;
    mask[index] = 0;
    queue[0] = index;
    let last = 1;
    let left = width;
    let right = 0;
    let top = height;
    let bottom = 0;
    for (let first = 0; first < last; first += 1) {
      const point = queue[first];
      const row = Math.floor(point / width);
      const col = point % width;
      left = Math.min(left, col);
      right = Math.max(right, col);
      top = Math.min(top, row);
      bottom = Math.max(bottom, row);
      for (let dy = -1; dy <= 1; dy += 1) {
        for (let dx = -1; dx <= 1; dx += 1) {
          const nx = col + dx;
          const ny = row + dy;
          const neighbor = ny * width + nx;
          if (nx < 0 || ny < 0 || nx >= width || ny >= height || !mask[neighbor]) continue;
          mask[neighbor] = 0;
          queue[last++] = neighbor;
        }
      }
    }
    if (last >= 4) {
      boxes.push({ x: x + left, y: y + top, width: right - left + 1, height: bottom - top + 1, count: last });
    }
  }
  return boxes;
}

function atPixel(image, x, y) {
  if (x < 0 || y < 0 || x >= image.width || y >= image.height) return 255;
  return image.pixels[y * image.width + x];
}

function findGrid(image) {
  const minimumSide = Math.min(image.width, image.height) * .28;
  const candidates = darkComponents(image, 66)
    .filter(box => Math.min(box.width, box.height) >= minimumSide &&
      Math.abs(box.width - box.height) / Math.max(box.width, box.height) < .11)
    .sort((a, b) => b.width * b.height - a.width * a.height);

  for (const box of candidates) {
    const right = box.x + box.width - 1;
    const bottom = box.y + box.height - 1;
    const sides = [0, 0, 0, 0];
    const samples = 60;
    for (let i = 1; i <= samples; i += 1) {
      const col = Math.round(box.x + (right - box.x) * i / (samples + 1));
      const row = Math.round(box.y + (bottom - box.y) * i / (samples + 1));
      sides[0] += Number(Math.min(atPixel(image, col, box.y), atPixel(image, col, box.y + 1)) < 96);
      sides[1] += Number(Math.min(atPixel(image, col, bottom), atPixel(image, col, bottom - 1)) < 96);
      sides[2] += Number(Math.min(atPixel(image, box.x, row), atPixel(image, box.x + 1, row)) < 96);
      sides[3] += Number(Math.min(atPixel(image, right, row), atPixel(image, right - 1, row)) < 96);
    }
    if (sides.every(dark => dark / samples > .77)) return box;
  }
  throw new Error("چهار طرف جدول پیدا نشد. تصویری بفرست که جدول و تمام سرنخ‌ها در آن دیده شوند.");
}

function normalizeGrid(image, rect) {
  const pixels = new Uint8Array(NORMAL_SIDE * NORMAL_SIDE);
  const ice = new Uint8Array(pixels.length);
  for (let y = 0; y < NORMAL_SIDE; y += 1) {
    const sy = rect.y + (y - GRID_ORIGIN) * (rect.height - 1) / GRID_SIDE;
    const top = Math.floor(sy);
    const dy = sy - top;
    for (let x = 0; x < NORMAL_SIDE; x += 1) {
      const sx = rect.x + (x - GRID_ORIGIN) * (rect.width - 1) / GRID_SIDE;
      const left = Math.floor(sx);
      const dx = sx - left;
      const upper = atPixel(image, left, top) * (1 - dx) + atPixel(image, left + 1, top) * dx;
      const lower = atPixel(image, left, top + 1) * (1 - dx) + atPixel(image, left + 1, top + 1) * dx;
      const index = y * NORMAL_SIDE + x;
      pixels[index] = Math.round(upper * (1 - dy) + lower * dy);
      const cx = Math.round(sx);
      const cy = Math.round(sy);
      if (cx >= 0 && cx < image.width && cy >= 0 && cy < image.height) {
        ice[index] = image.ice[cy * image.width + cx];
      }
    }
  }
  return { width: NORMAL_SIDE, height: NORMAL_SIDE, pixels, ice };
}

function hasIce(image, left, top, right, bottom) {
  let count = 0;
  let total = 0;
  for (let y = Math.ceil(top); y < bottom; y += 2) {
    for (let x = Math.ceil(left); x < right; x += 2) {
      count += image.ice[y * image.width + x];
      total += 1;
    }
  }
  return count / total >= .25;
}

function hiddenClues(image, size) {
  const step = GRID_SIDE / size;
  const test = vertical => Array.from({ length: size }, (_, index) => {
    const start = GRID_ORIGIN + index * step + 3;
    const end = start + step - 6;
    return vertical
      ? hasIce(image, start, GRID_ORIGIN - 114, end, GRID_ORIGIN - 7)
      : hasIce(image, GRID_ORIGIN - 105, start, GRID_ORIGIN - 8, end);
  });
  return { rows: test(false), columns: test(true) };
}

export function readBoard(image, grid, size) {
  const stepX = (grid.width - 1) / size;
  const stepY = (grid.height - 1) / size;
  return Array.from({ length: size }, (_, row) => Array.from({ length: size }, (_, col) => {
    const x = grid.x + (col + .5) * stepX;
    const y = grid.y + (row + .5) * stepY;
    const valueAt = (dx, dy) => atPixel(image, Math.round(x + dx * stepX), Math.round(y + dy * stepY));
    const offsets = [-.32, -.16, 0, .16, .32];
    let dark = 0;
    for (const dx of offsets) {
      for (const dy of offsets) dark += Number(valueAt(dx, dy) < 125);
    }
    if (dark >= 19) return 1;

    const diagonals = [[-.17, -.17], [.17, -.17], [0, 0], [-.17, .17], [.17, .17]];
    const sides = [[-.25, 0], [.25, 0], [0, -.25], [0, .25]];
    const diagonalInk = diagonals.filter(([dx, dy]) => valueAt(dx, dy) < 200).length;
    return diagonalInk >= 4 && sides.every(([dx, dy]) => valueAt(dx, dy) >= 225) ? 2 : 0;
  }));
}

function gridLineEvidence(image, position, vertical) {
  const read = vertical
    ? (coordinate, offset) => atPixel(image, coordinate, offset)
    : (coordinate, offset) => atPixel(image, offset, coordinate);
  let best = 0;
  for (let shift = -2; shift <= 2; shift += 1) {
    const center = Math.round(position) + shift;
    let gridScore = 0;
    let gutterScore = 0;
    for (let index = 0; index < 32; index += 1) {
      const grid = GRID_ORIGIN + 12 + index * 16;
      const gutter = GRID_ORIGIN - 13 - index * 3;
      const lineContrast = Math.min(read(center - 5, grid), read(center + 5, grid)) - read(center, grid);
      const gutterContrast = read(center, gutter) - Math.max(read(center - 5, gutter), read(center + 5, gutter));
      gridScore += Math.min(42, Math.max(0, lineContrast));
      gutterScore += Math.min(18, Math.max(0, gutterContrast));
    }
    best = Math.max(best, (gridScore + gutterScore) / 32);
  }
  return best;
}

function measureGridSize(image) {
  const scores = SCREENSHOT_SIZES.map(size => {
    const evidence = [];
    for (let index = 1; index < size; index += 1) {
      const at = GRID_ORIGIN + GRID_SIDE * index / size;
      evidence.push(gridLineEvidence(image, at, true), gridLineEvidence(image, at, false));
    }
    const lines = evidence.filter(strength => strength >= 7).length;
    return { size, quality: lines / evidence.length };
  });
  const size = scores.findLast(candidate => candidate.quality >= .72)?.size;
  if (!size) throw new Error("اندازهٔ جدول مشخص نشد. تصویر کامل جدول ۵×۵، ۱۰×۱۰ یا ۱۵×۱۵ را انتخاب کن.");
  return size;
}

function glyphShape(image, box, threshold) {
  const shape = new Uint8Array(GLYPH_WIDTH * GLYPH_HEIGHT);
  for (let y = 0; y < GLYPH_HEIGHT; y += 1) {
    for (let x = 0; x < GLYPH_WIDTH; x += 1) {
      let ink = 0;
      for (const dy of [.25, .75]) {
        for (const dx of [.25, .75]) {
          const col = box.x + Math.floor((x + dx) * box.width / GLYPH_WIDTH);
          const row = box.y + Math.floor((y + dy) * box.height / GLYPH_HEIGHT);
          ink += Number(atPixel(image, col, row) < threshold);
        }
      }
      shape[y * GLYPH_WIDTH + x] = ink;
    }
  }
  return shape;
}

function buildDigitTemplates() {
  const canvas = document.createElement("canvas");
  canvas.width = 52;
  canvas.height = 56;
  const context = canvas.getContext("2d", { willReadFrequently: true });
  const templates = [];
  for (const font of ['"Vazirmatn Variable"', 'Arial']) {
    for (const size of [19, 23, 34]) {
      for (const weight of [400, 500]) {
        context.font = `${weight} ${size}px ${font}`;
        for (let digit = 0; digit <= 9; digit += 1) {
          context.fillStyle = "#fff";
          context.fillRect(0, 0, canvas.width, canvas.height);
          context.fillStyle = "#000";
          context.fillText(String(digit), 10, 42);
          const image = grayscale(context.getImageData(0, 0, canvas.width, canvas.height));
          for (const threshold of [120, 192]) {
            const box = darkComponents(image, threshold).sort((a, b) => b.count - a.count)[0];
            if (box) templates.push({ digit, ratio: box.width / box.height, shape: glyphShape(image, box, threshold) });
          }
        }
      }
    }
  }
  return templates;
}

function readDigit(image, box, threshold, templates) {
  const shape = glyphShape(image, box, threshold);
  const ratio = box.width / box.height;
  let best;
  for (const template of templates) {
    let difference = 0;
    let union = 0;
    for (let i = 0; i < shape.length; i += 1) {
      difference += Math.abs(shape[i] - template.shape[i]);
      union += Math.max(shape[i], template.shape[i]);
    }
    const score = difference / union + .58 * Math.abs(template.ratio - ratio);
    if (!best || score < best.score) best = { digit: template.digit, score };
  }
  return { ...box, ...best, cx: box.x + box.width / 2, cy: box.y + box.height / 2 };
}

function collectDigits(image, area, threshold, templates) {
  return darkComponents(image, threshold, area)
    .filter(box => box.height >= 10 && box.height <= 30 && box.width >= 3 &&
      box.width / box.height >= .2 && box.width / box.height <= .98 && box.count >= 11)
    .map(box => readDigit(image, box, threshold, templates));
}

function glyphScore(glyphs) {
  return glyphs.length ? glyphs.reduce((sum, glyph) => sum + glyph.score, 0) / glyphs.length : Infinity;
}

function readRows(digits, size, joinRatio) {
  const step = GRID_SIDE / size;
  return Array.from({ length: size }, (_, row) => {
    const center = GRID_ORIGIN + (row + .5) * step;
    const glyphs = digits.filter(digit => Math.abs(digit.cy - center) < .29 * step).sort((a, b) => a.cx - b.cx);
    const runs = [];
    for (const [index, glyph] of glyphs.entries()) {
      const previous = glyphs[index - 1];
      const last = runs.at(-1);
      const joined = last === 1 && 10 + glyph.digit <= size && previous &&
        glyph.cx - previous.cx < joinRatio * (glyph.height + previous.height) / 2;
      if (joined) runs[runs.length - 1] = 10 + glyph.digit;
      else runs.push(glyph.digit);
    }
    return { vector: runs, score: glyphScore(glyphs) };
  });
}

function readColumns(digits, size) {
  const step = GRID_SIDE / size;
  return Array.from({ length: size }, (_, col) => {
    const left = GRID_ORIGIN + col * step;
    const glyphs = digits.filter(glyph => glyph.cx > left && glyph.cx < left + step).sort((a, b) => a.cy - b.cy);
    const groups = [];
    for (const glyph of glyphs) {
      const previous = groups.at(-1);
      if (previous && Math.abs(glyph.cy - previous[0].cy) < glyph.height * .52) previous.push(glyph);
      else groups.push([glyph]);
    }
    const vector = groups.map(group => Number(group.sort((a, b) => a.cx - b.cx).map(glyph => glyph.digit).join("")));
    return { vector, score: glyphScore(glyphs) };
  });
}

const clueSum = vector => vector.reduce((sum, value) => sum + value, 0);

function normalizeClue(vector, size) {
  if (vector.length === 1 && vector[0] === 0) return [];
  if (!vector.length || vector.some(n => !Number.isInteger(n) || n <= 0)) return null;
  return clueSum(vector) + vector.length - 1 <= size ? vector : null;
}

export function validClueTotals(rows, columns) {
  const clean = (vectors, size) => vectors.map(vector =>
    vector === null ? null : Array.isArray(vector) ? normalizeClue(vector, size) ?? undefined : undefined);
  const cleanRows = clean(rows, columns.length);
  const cleanColumns = clean(columns, rows.length);
  if ([...cleanRows, ...cleanColumns].includes(undefined)) return null;
  const total = axis => axis.reduce((sum, clue) => sum + (clue === null ? 0 : clueSum(clue)), 0);
  const rowTotal = total(cleanRows);
  const colTotal = total(cleanColumns);
  const rowMissing = cleanRows.filter(clue => clue === null).length;
  const colMissing = cleanColumns.filter(clue => clue === null).length;
  return rowTotal <= colTotal + colMissing * rows.length && colTotal <= rowTotal + rowMissing * columns.length
    ? { rows: cleanRows, columns: cleanColumns } : null;
}

function rememberClues(options, readings, penalty = 0) {
  for (const [index, { vector, score }] of readings.entries()) {
    if (options[index].has('ice')) continue;
    const clue = normalizeClue(vector, options.length);
    if (!clue || score > .62) continue;
    const key = clue.join(",");
    const cost = score + penalty;
    if (!options[index].has(key) || cost < options[index].get(key).score) {
      options[index].set(key, { clue, score: cost });
    }
  }
}

function rankAxis(options) {
  let buckets = new Map([[0, [{ vectors: [], score: 0 }]]]);
  for (const choices of options) {
    const next = new Map();
    for (const [total, candidates] of buckets) {
      for (const { vectors, score } of candidates) {
        for (const option of choices.values()) {
          const sum = total + (option.clue === null ? 0 : clueSum(option.clue));
          if (!next.has(sum)) next.set(sum, []);
          next.get(sum).push({ vectors: [...vectors, option.clue], score: score + option.score });
        }
      }
    }
    for (const [sum, candidates] of next) {
      next.set(sum, candidates.sort((a, b) => a.score - b.score).slice(0, 12));
    }
    buckets = next;
  }
  return buckets;
}

export async function extractScreenshot(file, isSolvable) {
  const image = await readImagePixels(file);
  const grid = findGrid(image);
  const normalized = normalizeGrid(image, grid);
  const size = measureGridSize(normalized);
  return extractClues(normalized, size, () => readBoard(image, grid, size), isSolvable);
}

async function extractClues(normalized, size, getMarks, isSolvable) {
  const hidden = hiddenClues(normalized, size);
  const rowHidden = hidden.rows.filter(Boolean).length;
  const colHidden = hidden.columns.filter(Boolean).length;
  const marks = rowHidden + colHidden ? getMarks() : undefined;
  if (!digitTemplates) {
    await document.fonts.load('400 23px "Vazirmatn Variable"', "0123456789");
    digitTemplates = buildDigitTemplates();
  }

  const options = flags => flags.map(frozen =>
    frozen ? new Map([["ice", { clue: null, score: 0 }]]) : new Map());
  const rowOptions = options(hidden.rows);
  const colOptions = options(hidden.columns);
  const rowBand = { x: 33, y: GRID_ORIGIN + 3, width: 112, height: GRID_SIDE - 6 };
  const colBand = { x: GRID_ORIGIN + 2, y: 23, width: GRID_SIDE - 4, height: 123 };
  for (const threshold of [215, 210, 221, 204]) {
    const rowDigits = collectDigits(normalized, rowBand, threshold, digitTemplates);
    const colDigits = collectDigits(normalized, colBand, threshold, digitTemplates);
    for (const spacing of [.84, .81, .88]) {
      rememberClues(rowOptions, readRows(rowDigits, size, spacing), Math.abs(spacing - .84) * .1);
    }
    rememberClues(colOptions, readColumns(colDigits, size));
  }

  const candidates = [];
  const columns = rankAxis(colOptions);
  for (const [rowTotal, rowCandidates] of rankAxis(rowOptions)) {
    for (const [colTotal, colCandidates] of columns) {
      if (rowTotal > colTotal + colHidden * size || colTotal > rowTotal + rowHidden * size) continue;
      for (const row of rowCandidates) {
        for (const column of colCandidates) {
          const clues = { rows: row.vectors, columns: column.vectors };
          if (marks) clues.marks = marks;
          candidates.push({ clues, score: row.score + column.score });
        }
      }
    }
  }
  candidates.sort((a, b) => a.score - b.score);
  for (const { clues } of candidates.slice(0, 64)) {
    if (isSolvable(clues)) return clues;
  }
  throw new Error("سرنخ‌ها با اطمینان خوانده نشدند. تصویر واضحی بفرست که جدول و سرنخ‌های قابل‌دیدن در آن کامل باشند.");
}
