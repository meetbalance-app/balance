/**
 * WHERE BLOCKS GO WHEN THEY CHANGE SHEET — her §6 and §21, in one place.
 *
 * Two gestures move a block to another page: the chips under "naar pagina" in the inspector, and
 * letting go of a dragged block over the chip row ("tijdens het slepen worden de paginachips zelf
 * een doel"). They were one function and one hit-test apart from agreeing, so both live here and
 * the canvas and the studio call the same two.
 */

/** A page by its human number, or the sheet that does not exist yet (her `Nieuw` chip, the `+`). */
export type PageTarget = number | "new";

/**
 * The sheets after `ids` have moved onto `target`. Every moved block leaves the sheet it was on;
 * a sheet left empty disappears, which is her §21 ("een lege pagina komt niet in de PDF") applied
 * to the assignment rather than to the print. Order among the moved blocks is kept, and they land
 * at the END of the target sheet, after what was already there.
 */
export function pagesAfterMove(
  pages: readonly (readonly string[])[],
  ids: readonly string[],
  target: PageTarget,
): string[][] {
  const chosen = new Set(ids);
  const moving = ids.filter((id, index) => ids.indexOf(id) === index);
  const next = pages.map((sheet) => sheet.filter((id) => !chosen.has(id)));
  if (target === "new") next.push([...moving]);
  else {
    const at = Math.min(Math.max(target, 1), next.length) - 1;
    next[at] = [...(next[at] ?? []), ...moving];
  }
  return next.filter((sheet) => sheet.length > 0);
}

/**
 * THE SHEETS AFTER A DRAG LANDED `activeId` ON `overId` — the reorder on the paper itself. The
 * dragged block leaves its sheet and takes the place of the block it was dropped on: before it when
 * it came from further down the order, after it when it came from further up (dnd-kit's own
 * `arrayMove` reading). A sheet left empty disappears, as after a chip drop. The other sheets keep
 * their blocks and their order — a drag says where ONE block goes, nothing about the rest.
 */
export function pagesAfterReorder(
  pages: readonly (readonly string[])[],
  activeId: string,
  overId: string,
  orderedIds: readonly string[],
): string[][] {
  if (activeId === overId) return pages.map((sheet) => [...sheet]);
  const next = pages.map((sheet) => sheet.filter((id) => id !== activeId));
  const on = next.findIndex((sheet) => sheet.includes(overId));
  if (on < 0) return next.filter((sheet) => sheet.length > 0);
  const at = next[on]!.indexOf(overId);
  const after = orderedIds.indexOf(activeId) > orderedIds.indexOf(overId);
  next[on]!.splice(after ? at + 1 : at, 0, activeId);
  return next.filter((sheet) => sheet.length > 0);
}

/**
 * WHICH CHIP THE POINTER IS OVER, if any. dnd-kit only knows droppables inside its own context and
 * the chips live above the paper in a context of their own, so the drop on a chip is decided by
 * geometry: the last pointer position against the chips' boxes. `null` means the pointer is not
 * over a chip, and the drag is the reorder it always was.
 */
export function chipUnderPointer(
  chips: Iterable<readonly [PageTarget, Pick<DOMRect, "left" | "right" | "top" | "bottom">]>,
  x: number,
  y: number,
): PageTarget | null {
  for (const [target, box] of chips) {
    if (x >= box.left && x <= box.right && y >= box.top && y <= box.bottom) return target;
  }
  return null;
}
