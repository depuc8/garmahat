// Browser-side registry of media the simulator has uploaded (key → playable URL).
// In the real pipeline the dashboard resolves media via signed URLs (T09).
export interface MediaInfo { url: string; durationS?: number; mimeType?: string }
const registry = new Map<string, MediaInfo>();
export const registerMedia = (key: string, info: MediaInfo): void => void registry.set(key, info);
export const mediaInfo = (key: string): MediaInfo | undefined => registry.get(key);
export const clearMedia = (): void => registry.clear();
