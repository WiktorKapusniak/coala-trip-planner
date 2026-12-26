"use client";

import { signOut } from "@/lib/auth";

/** Who is logged in and the way out. Nothing to show when the app runs without accounts. */
export function Account({ email, className = "" }: { email: string | null; className?: string }) {
  if (!email) return null;
  return (
    <>
      <button
        type="button"
        popoverTarget="account"
        aria-label={`Konto ${email}`}
        className={`press grid size-11 shrink-0 place-items-center rounded-full font-semibold uppercase ${className}`}
      >
        {email[0]}
      </button>
      <div
        id="account"
        popover="auto"
        className="inset-auto top-16 right-4 m-0 w-72 rounded-card bg-white p-2 text-ink shadow-[0_0_0_0.5px_rgb(0_0_0/0.14),0_18px_50px_rgb(0_0_0/0.2)] sm:right-7"
      >
        <p className="truncate px-3 pt-2 pb-1 text-small text-soft">{email}</p>
        <button
          type="button"
          onClick={signOut}
          className="min-h-11 w-full rounded-row px-3 text-left font-medium hover:bg-fill"
        >
          Wyloguj
        </button>
      </div>
    </>
  );
}
