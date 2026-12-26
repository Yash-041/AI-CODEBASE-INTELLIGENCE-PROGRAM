interface Run { finished: Promise<void>; cancel: () => void }
export function generate(element: HTMLElement, options?: Record<string, unknown>): Run
export function scan(element: HTMLElement, options?: Record<string, unknown>): Run
