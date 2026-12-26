const API_URL = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

/**
 * Minutes a video usually takes, measured by the API on the last ones it made.
 * Null when it is not known: then nothing is promised.
 */
export async function usualMinutes(): Promise<number | null> {
  try {
    const response = await fetch(`${API_URL}/health`, {
      next: { revalidate: 300 },
      signal: AbortSignal.timeout(1500),
    });
    const { minutes }: { minutes?: unknown } = await response.json();
    return typeof minutes === "number" && minutes > 0 ? minutes : null;
  } catch {
    return null;
  }
}
