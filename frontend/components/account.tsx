"use client";

import { useRef, useState } from "react";
import { signOut } from "@/lib/auth";
import { Icon } from "./icon";
import { ProfileDialog } from "./profile-dialog";

const ITEM = "min-h-11 w-full rounded-row px-3 text-left font-medium hover:bg-fill";

/** The profile and the way out. `email` is empty when the app runs without accounts. */
export function Account({ email, className = "" }: { email: string | null; className?: string }) {
  const menu = useRef<HTMLDivElement>(null);
  const [profile, setProfile] = useState(false);
  return (
    <>
      <button
        type="button"
        popoverTarget="account"
        aria-label={email ? `Konto ${email}` : "Twój profil"}
        className={`press grid size-11 shrink-0 place-items-center rounded-full font-semibold uppercase ${className}`}
      >
        {email ? email[0] : <Icon name="person" />}
      </button>
      <div
        ref={menu}
        id="account"
        popover="auto"
        className="inset-auto top-16 right-4 m-0 w-72 rounded-card bg-white p-2 text-ink shadow-[0_0_0_0.5px_rgb(0_0_0/0.14),0_18px_50px_rgb(0_0_0/0.2)] sm:right-7"
      >
        {email && <p className="truncate px-3 pt-2 pb-1 text-small text-soft">{email}</p>}
        <button
          type="button"
          onClick={() => {
            menu.current?.hidePopover();
            setProfile(true);
          }}
          className={ITEM}
        >
          Twój profil
        </button>
        {email && (
          <button type="button" onClick={signOut} className={ITEM}>
            Wyloguj
          </button>
        )}
      </div>
      {profile && <ProfileDialog onClose={() => setProfile(false)} />}
    </>
  );
}
