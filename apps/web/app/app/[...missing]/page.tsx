import { notFound } from "next/navigation";

/** An address the app does not have answers inside the app: its menu stays, with the way back to the videos. */
export default function MissingPage(): never {
  notFound();
}
