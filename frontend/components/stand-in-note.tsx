/** Without a key the app runs on simple rules, and the user has to know how to talk to them. */
export function StandInNote({ className = "" }: { className?: string }) {
  return (
    <p className={`rounded-tile bg-white px-4 py-2.5 text-left text-small text-pretty text-soft ${className}`}>
      Tryb próbny bez AI: ceny są prawdziwe, ale rozumiem tylko zdania takie jak
      „Warszawa - Barcelona, 2027-05-08 do 2027-05-15, 2 osoby, 5000 zł”.
    </p>
  );
}
