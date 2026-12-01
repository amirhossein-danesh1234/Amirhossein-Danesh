export function hasHiddenClues(rows, columns) {
  return rows.includes(null) || columns.includes(null);
}

export function solveHiddenClues(cells, rows, columns, infer, prove = true) {
  const initial = infer(cells, rows, columns);
  if (!initial) return null;
  let budget = prove ? 14000 : 1500;
  function search(board, hypothesis) {
    if (budget-- <= 0) return undefined; // An unsearched branch is not a contradiction.
    const current = hypothesis ?? infer(board, rows, columns);
    if (!current) return null;
    const { branch, cells: inferred } = current;
    if (!branch) {
      const row = inferred.findIndex(line => line.includes(0));
      if (row < 0) return inferred;
      const col = inferred[row].indexOf(0);
      for (const mark of [1, 2]) {
        const copy = inferred.map(line => [...line]);
        copy[row][col] = mark;
        const result = search(copy);
        if (result !== null) return result;
      }
      return null;
    }
    for (const { occupied } of branch.placements) {
      const copy = inferred.map(line => [...line]);
      for (const [index, black] of occupied.entries()) {
        const { row, col } = branch.location(index);
        copy[row][col] = black ? 1 : 2;
      }
      const result = search(copy);
      if (result !== null) return result;
    }
    return null;
  }

  const witness = search(cells, initial);
  if (!witness) return witness;
  if (!prove) return { cells: initial.cells };

  const certain = initial.cells;
  const ambiguous = new Set();
  const width = columns.length;
  for (const [row, line] of certain.entries()) {
    for (const [col, mark] of line.entries()) {
      if (mark !== 0 || ambiguous.has(row * width + col)) continue;
      const trial = certain.map(values => [...values]);
      trial[row][col] = witness[row][col] === 1 ? 2 : 1;
      const alternative = search(trial);
      if (alternative === null) {
        certain[row][col] = witness[row][col];
      } else if (alternative) {
        for (const [r, values] of alternative.entries()) {
          for (const [c, value] of values.entries()) {
            if (value !== witness[r][c]) ambiguous.add(r * width + c);
          }
        }
      }
    }
  }
  return { cells: certain };
}
