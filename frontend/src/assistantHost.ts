// Native modal dialogs put the rest of the page in an inert layer. Mount the assistant
// inside the active drawer so the operator can ask about a record without closing it.
const drawers: HTMLDialogElement[] = [];
const listeners = new Set<() => void>();

export function registerAssistantDrawer(node: HTMLDialogElement) {
  drawers.push(node);
  listeners.forEach(change => change());
  return () => {
    const index = drawers.indexOf(node);
    if (index !== -1) drawers.splice(index,1);
    listeners.forEach(change => change());
  };
}

export function mountAssistant(host: HTMLElement) {
  const move = () => (drawers.at(-1) ?? document.body).append(host);
  move();
  listeners.add(move);
  return () => { listeners.delete(move); host.remove(); };
}

export const ASK_ON_SCREEN = "workspace:ask-on-screen";
