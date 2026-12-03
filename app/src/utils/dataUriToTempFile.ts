/** Konversi data URI base64 ke file cache lokal */

import * as FileSystem from 'expo-file-system/legacy';

const tempFileCache = new Map<string, string>();

export const dataUriToTempFile = async (dataUri: string): Promise<string> => {
  const cached = tempFileCache.get(dataUri);
  if (cached) return cached;

  const match = /^data:image\/(\w+);base64,(.+)$/.exec(dataUri);
  if (!match) return dataUri; // Bukan data URI → kembalikan apa adanya

  const ext = match[1] === 'jpeg' ? 'jpg' : match[1];
  const b64 = match[2];
  const path = `${FileSystem.cacheDirectory}zoom_${Date.now()}_${Math.floor(Math.random() * 1e6)}.${ext}`;

  await FileSystem.writeAsStringAsync(path, b64, {
    encoding: FileSystem.EncodingType.Base64,
  });

  tempFileCache.set(dataUri, path);
  return path;
};
