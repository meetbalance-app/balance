export const ACCEPTED_RECEIPT_FILES =
  ".png,.jpg,.jpeg,.webp,.heic,.heif,.pdf,image/png,image/jpeg,image/webp,image/heic,image/heif,application/pdf";

export const MAX_RECEIPT_UPLOAD_BYTES = 10 * 1024 * 1024;

export async function compressReceiptImageIfNeeded(file: File): Promise<File> {
  if (!file.type.startsWith("image/")) {
    return file;
  }

  try {
    // Loaded on demand so the compression library stays out of the initial bundle.
    const { default: imageCompression } = await import("browser-image-compression");
    return await imageCompression(file, {
      maxSizeMB: 1.8,
      maxWidthOrHeight: 2200,
      useWebWorker: true,
      initialQuality: 0.85,
      fileType: file.type || undefined,
    });
  } catch {
    return file;
  }
}
