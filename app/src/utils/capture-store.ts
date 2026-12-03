/** Store in-memory untuk menyimpan data capture kamera */

export interface CaptureData {
  /** Base64 murni TANPA prefix data URI (bila tersedia dari kamera). */
  base64?: string;
  /** URI file lokal (file://...) — fallback bila base64 tidak tersedia. */
  uri?: string;
  /** Kualitas kompresi yang dipakai saat capture. */
  quality?: number;
}

let lastCapture: CaptureData | null = null;

export function setLastCapture(data: CaptureData | null): void {
  lastCapture = data;
}

export function getLastCapture(): CaptureData | null {
  return lastCapture;
}
