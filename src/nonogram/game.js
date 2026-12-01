import { extractScreenshot, SCREENSHOT_SIZES, validClueTotals } from './screenshot-import.js';
import { hasHiddenClues, solveHiddenClues } from './partial-solver.js';

const puzzles = [
  [
    "....##....",
    "...####...",
    "...####...",
    "..##..##..",
    "..##..##..",
    "..######..",
    ".########.",
    "###.##.###",
    "#...##...#",
    "...####...",
  ],
  [
    "...####...",
    "..######..",
    ".########.",
    "##########",
    "##..##..##",
    "##########",
    ".###..###.",
    "..######..",
    "...####...",
    "....##....",
  ],
  [
    ".....#....",
    "...#####..",
    "..#######.",
    ".#########",
    "##########",
    "...#.#....",
    ".....#....",
    ".....#....",
    "..#..#....",
    "..####....",
  ],
];

const UNKNOWN = 0;
const FILLED = 1;
const CROSSED = 2;

function getRuns(line) {
  const runs = [];
  let run = 0;
  for (const value of line) {
    if (value === FILLED) {
      run += 1;
    } else if (run) {
      runs.push(run);
      run = 0;
    }
  }
  if (run) runs.push(run);
  return runs;
}

function overlapCells(clues, lineSize) {
  if (clues.length === 0) return [];

  const packedLength = clues.reduce((sum, run) => sum + run, 0) + clues.length - 1;
  const slack = lineSize - packedLength;
  if (slack < 0) return [];

  const positions = [];
  let leftmostStart = 0;
  for (const run of clues) {
    const rightmostStart = leftmostStart + slack;
    const overlapLength = Math.max(0, run - slack);
    for (let offset = 0; offset < overlapLength; offset += 1) {
      positions.push(rightmostStart + offset);
    }
    leftmostStart += run + 1;
  }
  return positions;
}

function compatiblePlacements(marks, clues) {
  const placements = [];
  const occupied = marks.map(() => false);
  const starts = [];
  const minimum = [];
  for (let i = clues.length - 1; i >= 0; i -= 1) {
    minimum[i] = clues[i] + (i + 1 < clues.length ? 1 + minimum[i + 1] : 0);
  }

  function place(group, nextStart) {
    if (group === clues.length) {
      const compatible = marks.every((mark, index) =>
        mark === UNKNOWN || occupied[index] === (mark === FILLED)
      );
      if (compatible) placements.push({ starts: [...starts], occupied: [...occupied] });
      return;
    }
    for (let start = nextStart; start <= marks.length - minimum[group]; start += 1) {
      const end = start + clues[group];
      if (marks.slice(start, end).includes(CROSSED)) continue;
      starts.push(start);
      occupied.fill(true, start, end);
      place(group + 1, end + 1);
      occupied.fill(false, start, end);
      starts.pop();
    }
  }

  place(0, 0);
  return placements;
}

function completedGroupEdges(marks, clues, placements) {
  const edges = new Set();
  for (const [group, start] of placements[0].starts.entries()) {
    const length = clues[group];
    const end = start + length;
    if (!marks.slice(start, end).every(mark => mark === FILLED)) continue;

    // An observed block can have a different clue index in another placement.
    const alwaysComplete = placements.every(placement =>
      placement.starts.some((position, index) => position === start && clues[index] === length)
    );
    if (alwaysComplete) {
      if (start > 0) edges.add(start - 1);
      if (end < marks.length) edges.add(end);
    }
  }
  return [...edges];
}

function completedClueIndices(marks, clues) {
  if (!marks.includes(FILLED)) return [];
  const placements = compatiblePlacements(marks, clues);
  if (!placements.length) return [];

  return clues.flatMap((length, group) => {
    const start = placements[0].starts[group];
    const allBlack = marks.slice(start, start + length).every(mark => mark === FILLED);
    const identified = placements.every(placement => placement.starts[group] === start);
    return allBlack && identified ? [group] : [];
  });
}

function anchoredGroupChanges(marks, clues, placements) {
  for (const [index, mark] of marks.entries()) {
    if (mark !== FILLED) continue;
    for (const step of [1, -1]) {
      const boundary = index - step;
      if (boundary >= 0 && boundary < marks.length && marks[boundary] !== CROSSED) continue;

      const atAnchor = (start, group) =>
        (step === 1 ? start : start + clues[group] - 1) === index;
      const group = placements[0].starts.findIndex(atAnchor);
      if (group < 0 || !placements.every(({ starts }) => atAnchor(starts[group], group))) continue;

      const changes = [];
      for (let offset = 1; offset < clues[group]; offset += 1) {
        const position = index + step * offset;
        if (marks[position] === UNKNOWN) changes.push({ index: position, value: FILLED });
      }
      const end = index + step * clues[group];
      if (marks[end] === UNKNOWN) changes.push({ index: end, value: CROSSED });
      if (changes.length) return changes;
    }
  }
  return [];
}

function cellsWithoutRoom(marks, _clues, placements) {
  return marks.flatMap((mark, index) =>
    mark === UNKNOWN && placements.every(placement => !placement.occupied[index]) ? [index] : []
  );
}

function sameClues(actual, expected) {
  return actual.length === expected.length && actual.every((value, index) => value === expected[index]);
}

function hasCluePattern(marks, clues) {
  return clues !== null && sameClues(getRuns(marks), clues);
}

function unmarkedInCompletedLine(marks, clues) {
  if (!hasCluePattern(marks, clues)) return [];
  return marks.flatMap((mark, index) => mark === UNKNOWN ? [index] : []);
}

function isClosedLine(marks, clues) {
  return !marks.includes(UNKNOWN) && hasCluePattern(marks, clues);
}

function* boardLines(cells, rows, columns) {
  for (const [row, clues] of rows.entries()) {
    yield { clues, marks: cells[row], location: col => ({ row, col }) };
  }
  for (const [col, clues] of columns.entries()) {
    const marks = cells.map(row => row[col]);
    yield { clues, marks, location: row => ({ row, col }) };
  }
}

function inferBoard(cells, rows, columns) {
  const inferred = cells.map(row => [...row]);
  let branch;
  let changed;
  do {
    branch = null;
    changed = false;
    for (const { clues, marks, location } of boardLines(inferred, rows, columns)) {
      if (clues === null) continue;
      const placements = compatiblePlacements(marks, clues);
      if (!placements.length) return null;
      if (placements.length > 1 && (!branch || placements.length < branch.placements.length)) {
        branch = { placements, location };
      }
      for (const [index, mark] of marks.entries()) {
        if (mark !== UNKNOWN) continue;
        const filled = placements[0].occupied[index];
        if (!placements.every(placement => placement.occupied[index] === filled)) continue;
        const { row, col } = location(index);
        inferred[row][col] = filled ? FILLED : CROSSED;
        changed = true;
      }
    }
  } while (changed);
  return { cells: inferred, branch };
}

function findSolution(inference, rows, columns) {
  if (!inference) return null;
  if (!inference.branch) return inference.cells;

  const { placements, location } = inference.branch;
  for (const { occupied } of placements) {
    const candidate = inference.cells.map(row => [...row]);
    for (const [index, filled] of occupied.entries()) {
      const { row, col } = location(index);
      candidate[row][col] = filled ? FILLED : CROSSED;
    }
    const solution = findSolution(inferBoard(candidate, rows, columns), rows, columns);
    if (solution) return solution;
  }
  return null;
}

function createPuzzle(image) {
  const solution = image.map(row => Array.from(row, pixel => pixel === "#" ? FILLED : UNKNOWN));
  const rows = solution.map(getRuns);
  const columns = solution[0].map((_, col) => getRuns(solution.map(row => row[col])));
  return createCluePuzzle(rows, columns);
}

function createCluePuzzle(rows, columns, marks) {
  const start = marks ?? rows.map(() => columns.map(() => UNKNOWN));
  return {
    rows,
    columns,
    initial: start,
    cells: start.map(line => [...line]),
    history: [],
    revealed: new Set(),
  };
}

const IMPORT_KEY = "nonogram.image-clues.v1";

function loadImportedClues() {
  try {
    const puzzles = JSON.parse(localStorage.getItem(IMPORT_KEY) || "[]");
    if (!Array.isArray(puzzles)) return [];
    return puzzles.flatMap(item => {
      const { rows, columns, marks } = item ?? {};
      if (!Array.isArray(rows) || !Array.isArray(columns) || rows.length !== columns.length ||
        !SCREENSHOT_SIZES.includes(rows.length) ||
        ![...rows, ...columns].every(vector => vector === null || Array.isArray(vector))) return [];
      const encodeEmpty = vector => vector?.length === 0 ? [0] : vector;
      const valid = validClueTotals(rows.map(encodeEmpty), columns.map(encodeEmpty));
      if (!valid) return [];
      if (Array.isArray(marks) && marks.length === rows.length && marks.every(line =>
        Array.isArray(line) && line.length === columns.length && line.every(mark => [0, 1, 2].includes(mark)))) {
        valid.marks = marks;
      }
      return [valid];
    });
  } catch {
    return [];
  }
}

const $ = id => document.getElementById(id);
const numberFormat = new Intl.NumberFormat("fa-IR", { useGrouping: false });
const fa = value => numberFormat.format(value);
const board = $("board");
const puzzleSelect = $("puzzle-select");
const status = $("status");
const gameMenu = $("game-menu");
const importedClues = loadImportedClues();
const states = [...puzzles.map(createPuzzle), ...importedClues.map(({ rows, columns, marks }) => createCluePuzzle(rows, columns, marks))];
const cellLabels = ["نامشخص", "سیاه", "ضربدر"];
const keyOf = (row, col) => row * state.columns.length + col;

let state = states[0];
let mode = FILLED;
let cells;
let rowHeaders;
let columnHeaders;
let activeCell;
let boardBusy = false;

const CELL_DELAY = 72;
const PHASE_DELAY = 260;
const delay = milliseconds => new Promise(resolve => setTimeout(resolve, milliseconds));
const columnMarks = col => state.cells.map(line => line[col]);

function isClosedCell(row, col) {
  return isClosedLine(state.cells[row], state.rows[row]) ||
    isClosedLine(columnMarks(col), state.columns[col]);
}

function addClue(parent, clues, direction, index, major, extent) {
  const clue = document.createElement("div");
  clue.className = `clue ${direction}-clue`;
  const isColumn = direction === "column";
  clue.setAttribute("role", isColumn ? "columnheader" : "rowheader");
  if (clues === null) clue.classList.add('frozen');
  clue.dataset.label = `${isColumn ? "ستون" : "سطر"} ${fa(index + 1)}، سرنخ ${clues === null ? "یخ‌زده" : clues.length ? clues.map(fa).join("، ") : "خالی"}`;
  if (major && index < extent - 1) clue.classList.add(isColumn ? "major-end" : "major-bottom");
  for (const value of clues === null ? [null] : clues.length ? clues : [0]) {
    const numeral = document.createElement("span");
    numeral.textContent = value === null ? "❄" : fa(value);
    clue.append(numeral);
  }
  parent.append(clue);
  return clue;
}

function createBoardRow() {
  const line = document.createElement("div");
  line.className = "board-row";
  line.setAttribute("role", "row");
  return line;
}

function makeBoard() {
  const height = state.rows.length;
  const width = state.columns.length;
  board.style.setProperty("--size", width);
  board.dataset.size = width;
  board.style.setProperty("--clue-lines", Math.max(1, ...state.columns.map(vector => vector?.length ?? 1)));
  board.style.setProperty("--row-clue-units", Math.max(0, ...state.rows.map(vector =>
    vector?.reduce((units, value) => units + String(value).length + .52, -.52) ?? 1
  )));
  const header = createBoardRow();
  const corner = document.createElement("div");
  corner.className = "corner";
  corner.setAttribute("role", "presentation");
  header.append(corner);

  columnHeaders = state.columns.map((clues, col) => addClue(header, clues, "column", col, (col + 1) % 5 === 0, width));
  rowHeaders = [];
  activeCell = null;
  const lines = [header];
  cells = state.rows.map((clues, row) => {
    const line = createBoardRow();
    lines.push(line);
    const rowBoundary = (row + 1) % 5 === 0 && row < height - 1;
    rowHeaders.push(addClue(line, clues, "row", row, rowBoundary, height));
    return state.columns.map((_, col) => {
      const cell = document.createElement("button");
      cell.type = "button";
      cell.className = "cell";
      cell.setAttribute("role", "gridcell");
      cell.dataset.row = row;
      cell.dataset.col = col;
      cell.tabIndex = row === 0 && col === 0 ? 0 : -1;
      if ((col + 1) % 5 === 0 && col < width - 1) cell.classList.add("major-end");
      if (rowBoundary) cell.classList.add("major-bottom");
      line.append(cell);
      return cell;
    });
  });
  board.replaceChildren(...lines);
  $("puzzle-size").textContent = `${fa(height)} × ${fa(width)} خانه`;
  render();
}

function updateClue(header, marks, clues, closed) {
  const completed = closed || clues === null ? [] : completedClueIndices(marks, clues);
  const suffix = closed ? "، بسته" : completed.length ? `، گروه‌های کامل ${completed.map(index => fa(index + 1)).join("، ")}` : "";
  header.classList.toggle("done", closed);
  header.setAttribute("aria-label", header.dataset.label + suffix);
  for (const [index, numeral] of Array.from(header.children).entries()) {
    numeral.classList.toggle("complete", closed || completed.includes(index));
  }
}

function render() {
  const closedRows = state.cells.map((line, row) => isClosedLine(line, state.rows[row]));
  const columns = state.columns.map((_, col) => columnMarks(col));
  const closedColumns = columns.map((marks, col) => isClosedLine(marks, state.columns[col]));
  for (const [row, line] of state.cells.entries()) {
    updateClue(rowHeaders[row], line, state.rows[row], closedRows[row]);
    for (const [col, value] of line.entries()) {
      const button = cells[row][col];
      const closed = closedRows[row] || closedColumns[col];
      const filled = value === FILLED;
      button.classList.toggle("filled", filled);
      button.classList.toggle("joins-right", filled && line[col + 1] === FILLED);
      button.classList.toggle("joins-down", filled && state.cells[row + 1]?.[col] === FILLED);
      button.classList.toggle("crossed", value === CROSSED);
      button.classList.toggle("revealed", state.revealed.has(keyOf(row, col)));
      button.setAttribute("aria-disabled", closed);
      button.setAttribute("aria-label", `سطر ${fa(row + 1)}، ستون ${fa(col + 1)}، ${cellLabels[value]}`);
    }
  }
  closedColumns.forEach((closed, col) => updateClue(columnHeaders[col], columns[col], state.columns[col], closed));
  const closedLines = [...closedRows, ...closedColumns];
  const closedCount = closedLines.filter(Boolean).length;
  const total = closedLines.length;
  $("progress-label").textContent = closedCount === total ? "آفرین! معما حل شد." : "سطرها و ستون‌های بسته";
  $("progress-count").textContent = `${fa(closedCount)} / ${fa(total)}`;
  $("undo").disabled = boardBusy || !state.history.length;
  $("reset").disabled = boardBusy || !state.cells.some((line, row) => line.some((value, col) => value !== state.initial[row][col]));
}

function recordMark(prior, row, col, value) {
  prior.push({ row, col, value: state.cells[row][col] });
  state.cells[row][col] = value;
}

async function animateMarks(changes, prior, onMark) {
  for (const { row, col, value } of changes) {
    if (state.cells[row][col] === value) continue;
    await delay(CELL_DELAY);
    recordMark(prior, row, col, value);
    onMark?.(value);
    state.revealed.add(keyOf(row, col));
    render();
  }
}

async function markCell(row, col, mark) {
  if (boardBusy || isClosedCell(row, col)) return;
  const value = state.cells[row][col] === mark ? UNKNOWN : mark;
  const prior = [];
  const revealed = state.revealed;
  state.revealed = new Set(revealed);
  state.revealed.delete(keyOf(row, col));
  recordMark(prior, row, col, value);
  status.textContent = "";
  const crosses = [
    ...unmarkedInCompletedLine(state.cells[row], state.rows[row]).map(x => ({ row, col: x, value: CROSSED })),
    ...unmarkedInCompletedLine(columnMarks(col), state.columns[col]).map(y => ({ row: y, col, value: CROSSED })),
  ];
  if (!crosses.length) {
    state.history.push({ prior, revealed });
    render();
    return;
  }

  setBoardBusy(true);
  try {
    await animateMarks(crosses, prior);
  } finally {
    state.history.push({ prior, revealed });
    setBoardBusy(false);
  }
}

function collectSolverChanges(value, findPositions) {
  const pending = new Map();
  for (const { clues, marks, location } of boardLines(state.cells, state.rows, state.columns)) {
    const positions = findPositions(marks, clues);
    if (positions === null) return null;
    for (const index of positions) {
      if (marks[index] === value || (value === CROSSED && marks[index] !== UNKNOWN)) continue;
      const { row, col } = location(index);
      pending.set(keyOf(row, col), { row, col, value });
    }
  }
  return [...pending.values()];
}

function findCrosses(rule) {
  return collectSolverChanges(CROSSED, (marks, clues) => {
    const placements = compatiblePlacements(marks, clues);
    return placements.length ? rule(marks, clues, placements) : null;
  });
}

function nextAnchoredGroup() {
  let next = [];
  for (const { clues, marks, location } of boardLines(state.cells, state.rows, state.columns)) {
    const placements = compatiblePlacements(marks, clues);
    if (!placements.length) return null;
    if (next.length) continue;
    next = anchoredGroupChanges(marks, clues, placements).map(({ index, value }) =>
      ({ ...location(index), value })
    );
  }
  return next;
}

function remainingMarks(target) {
  const changes = [];
  for (const [row, line] of target.entries()) {
    for (const [col, value] of line.entries()) {
      if (state.cells[row][col] === UNKNOWN && value !== UNKNOWN) changes.push({ row, col, value });
    }
  }
  return changes;
}

function setBoardBusy(busy) {
  boardBusy = busy;
  board.setAttribute("aria-busy", busy);
  for (const control of [puzzleSelect, $("paint-mode"), $("cross-mode"), $("apply-overlap"), $("open-import")]) {
    control.disabled = busy;
  }
  render();
}

async function runSolver() {
  if (boardBusy) return;
  const prior = [];
  const previousRevealed = state.revealed;
  const totals = { [FILLED]: 0, [CROSSED]: 0 };
  const { rows, columns } = state;
  let conflict = false;

  function showChanges(changes) {
    return animateMarks(changes, prior, value => {
      if (prior.length === 1) state.revealed = new Set();
      totals[value] += 1;
    });
  }

  setBoardBusy(true);
  try {
    if (hasHiddenClues(rows, columns)) {
      const partial = solveHiddenClues(state.cells, rows, columns, inferBoard);
      if (!partial) {
        status.textContent = partial === null ? "علامت‌ها با سرنخ‌های قابل‌دیدن سازگار نیستند." : "برای بررسی مطمئن، سرنخ‌های بیشتری لازم است.";
        return;
      }
      const changes = remainingMarks(partial.cells);
      status.textContent = "بررسی خانه‌های قطعی با سرنخ‌های قابل‌دیدن…";
      await showChanges(changes);
      status.textContent = changes.length ? fa(changes.length) + " خانهٔ قطعی علامت خورد. برای بررسی دوباره، تصویر تازهٔ بازی را وارد کن."
        : "علامت قطعی تازه‌ای پیدا نشد. پس از بازشدن یخ، تصویر تازه را وارد کن.";
      return;
    }
    const solution = findSolution(inferBoard(state.cells, rows, columns), rows, columns);
    if (!solution) {
      status.textContent = "علامت‌های فعلی با هیچ جواب کاملی سازگار نیستند. با «واگرد» علامت‌های قبلی را اصلاح کن.";
      return;
    }

    status.textContent = "مرحلهٔ ۱ از ۵ · سیاه‌کردن خانه‌های هم‌پوشان";
    const overlaps = collectSolverChanges(FILLED, (marks, clues) => overlapCells(clues, marks.length));
    await showChanges(overlaps.filter(({ row, col }) => !isClosedCell(row, col)));
    await delay(PHASE_DELAY);

    status.textContent = "مرحلهٔ ۲ از ۵ · بستن خط‌های کامل و ضربدر کنار گروه‌ها";
    await showChanges(collectSolverChanges(CROSSED, unmarkedInCompletedLine));
    const edges = findCrosses(completedGroupEdges);
    conflict = edges === null;
    if (edges) await showChanges(edges);
    await delay(PHASE_DELAY);

    let anchored = conflict ? null : nextAnchoredGroup();
    while (!conflict) {
      status.textContent = "مرحلهٔ ۳ از ۵ · تکمیل گروه‌ها از سمت ضربدر یا لبه";
      while (anchored?.length) {
        await showChanges(anchored);
        await showChanges(collectSolverChanges(CROSSED, unmarkedInCompletedLine));
        anchored = nextAnchoredGroup();
      }
      conflict = anchored === null;
      if (conflict) break;
      await delay(PHASE_DELAY);

      status.textContent = "مرحلهٔ ۴ از ۵ · حذف خانه‌هایی که برای هیچ گروهی جا ندارند";
      let emptyCells = findCrosses(cellsWithoutRoom);
      const addedCrosses = Boolean(emptyCells?.length);
      while (emptyCells?.length) {
        await showChanges(emptyCells);
        emptyCells = findCrosses(cellsWithoutRoom);
      }
      conflict = emptyCells === null;
      await delay(PHASE_DELAY);
      if (conflict || !addedCrosses) break;

      anchored = nextAnchoredGroup();
      conflict = anchored === null;
      if (!anchored?.length) break;
    }

    if (!conflict) {
      status.textContent = "مرحلهٔ ۵ از ۵ · تکمیل جدول با بررسی سطرها و ستون‌ها";
      const deductions = inferBoard(state.cells, rows, columns);
      if (deductions) {
        await showChanges(remainingMarks(deductions.cells));
        if (deductions.branch) {
          status.textContent = "مرحلهٔ ۵ از ۵ · ثبت جواب سازگار برای خانه‌های باقی‌مانده";
          await delay(PHASE_DELAY);
          await showChanges(remainingMarks(solution));
        }
        await delay(PHASE_DELAY);
      } else {
        conflict = true;
      }
    }
  } finally {
    if (prior.length) state.history.push({ prior, revealed: previousRevealed });
    setBoardBusy(false);
  }

  const summary = prior.length
    ? `${fa(totals[FILLED])} خانه سیاه شد و ${fa(totals[CROSSED])} خانه ضربدر خورد.`
    : "علامت تازه‌ای پیدا نشد.";
  status.textContent = conflict
    ? `${summary} علامت‌های فعلی با سرنخ‌های دست‌کم یک سطر یا ستون سازگار نیستند.`
    : `معما کامل حل شد. ${summary}`;
}

function setMode(next) {
  mode = next;
  $("paint-mode").setAttribute("aria-pressed", mode === FILLED);
  $("cross-mode").setAttribute("aria-pressed", mode === CROSSED);
}

function locationOf(target) {
  const cell = target.closest(".cell");
  return cell ? { row: Number(cell.dataset.row), col: Number(cell.dataset.col) } : null;
}

function clearActiveClues() {
  if (!activeCell) return;
  rowHeaders[activeCell.row].classList.remove("active");
  columnHeaders[activeCell.col].classList.remove("active");
  activeCell = null;
}

board.addEventListener("click", event => {
  const at = locationOf(event.target);
  if (at) markCell(at.row, at.col, mode);
});

board.addEventListener("contextmenu", event => {
  const at = locationOf(event.target);
  if (!at) return;
  event.preventDefault();
  markCell(at.row, at.col, CROSSED);
});

board.addEventListener("focusin", event => {
  const at = locationOf(event.target);
  if (!at) return;
  board.querySelector('.cell[tabindex="0"]')?.setAttribute("tabindex", "-1");
  event.target.tabIndex = 0;
  clearActiveClues();
  activeCell = at;
  rowHeaders[at.row].classList.add("active");
  columnHeaders[at.col].classList.add("active");
});

board.addEventListener("focusout", event => {
  if (!board.contains(event.relatedTarget)) clearActiveClues();
});

board.addEventListener("keydown", event => {
  const at = locationOf(event.target);
  if (!at) return;
  const arrows = { ArrowUp: [-1, 0], ArrowDown: [1, 0], ArrowLeft: [0, -1], ArrowRight: [0, 1] };
  if (Object.hasOwn(arrows, event.key)) {
    event.preventDefault();
    const [dy, dx] = arrows[event.key];
    cells[at.row + dy]?.[at.col + dx]?.focus();
  } else if (event.key.toLowerCase() === "x" && !event.repeat && !event.ctrlKey && !event.metaKey && !event.altKey) {
    event.preventDefault();
    markCell(at.row, at.col, CROSSED);
  }
});

$("paint-mode").addEventListener("click", () => setMode(FILLED));
$("cross-mode").addEventListener("click", () => setMode(CROSSED));
$("apply-overlap").addEventListener("click", runSolver);
$("undo").addEventListener("click", () => {
  const action = state.history.pop();
  if (!action) return;
  for (let index = action.prior.length - 1; index >= 0; index -= 1) {
    const { row, col, value } = action.prior[index];
    state.cells[row][col] = value;
  }
  state.revealed = action.revealed;
  status.textContent = "";
  render();
});

$("open-guide").addEventListener("click", () => $("guide").showModal());
$("open-import").addEventListener("click", () => {
  gameMenu.open = false;
  $("screenshot-file").click();
});
$("screenshot-file").addEventListener("change", async event => {
  const [image] = event.target.files;
  event.target.value = "";
  if (!image || boardBusy) return;

  setBoardBusy(true);
  status.textContent = "در حال پیدا کردن جدول و خواندن سرنخ‌ها…";
  try {
    const clues = await extractScreenshot(image, ({ rows, columns, marks }) => {
      const source = createCluePuzzle(rows, columns, marks);
      if (hasHiddenClues(rows, columns)) return Boolean(solveHiddenClues(source.cells, rows, columns, inferBoard, false));
      return Boolean(findSolution(inferBoard(source.cells, rows, columns), rows, columns));
    });
    let index = importedClues.findIndex(saved => JSON.stringify(saved) === JSON.stringify(clues));
    if (index < 0) {
      index = importedClues.length;
      importedClues.push(clues);
      states.push(createCluePuzzle(clues.rows, clues.columns, clues.marks));
      puzzleSelect.add(new Option(`تصویر ${fa(index + 1)}`, puzzles.length + index));
      try {
        localStorage.setItem(IMPORT_KEY, JSON.stringify(importedClues));
      } catch {
        // The imported puzzle is still available in this tab.
      }
    }
    puzzleSelect.value = puzzles.length + index;
    state = states[puzzleSelect.value];
    makeBoard();
    const hiddenCount = [...clues.rows, ...clues.columns].filter(clue => clue === null).length;
    status.textContent = hiddenCount ? fa(hiddenCount) + " سرنخ یخ‌زده پیدا شد. علامت‌های فعلی جدول وارد شدند."
      : "معمای " + fa(clues.rows.length) + " × " + fa(clues.columns.length) + " از تصویر آماده شد.";
  } catch (error) {
    status.textContent = error instanceof DOMException || !(error instanceof Error)
      ? "تصویر باز نشد. یک اسکرین‌شات JPG یا PNG انتخاب کن."
      : error.message;
  } finally {
    setBoardBusy(false);
  }
});
document.addEventListener("click", event => {
  if (gameMenu.open && !gameMenu.contains(event.target)) gameMenu.open = false;
});
gameMenu.addEventListener("keydown", event => {
  if (!gameMenu.open || event.key !== "Escape") return;
  gameMenu.open = false;
  gameMenu.querySelector("summary").focus();
});
$("reset").addEventListener("click", () => {
  $("reset-dialog").returnValue = "";
  $("reset-dialog").showModal();
});
$("reset-dialog").addEventListener("close", event => {
  if (event.target.returnValue !== "reset") return;
  state = createCluePuzzle(state.rows, state.columns, state.initial);
  states[puzzleSelect.value] = state;
  status.textContent = "";
  render();
});

for (const [index] of puzzles.entries()) {
  puzzleSelect.add(new Option(`معمای ${fa(index + 1)}`, index));
}
for (const [index] of importedClues.entries()) {
  puzzleSelect.add(new Option(`تصویر ${fa(index + 1)}`, puzzles.length + index));
}
puzzleSelect.addEventListener("change", () => {
  state = states[puzzleSelect.value];
  status.textContent = "";
  makeBoard();
});
makeBoard();
