type Props = React.ComponentProps<"button"> & { plain?: boolean };

/** The yellow button is for the main step on a screen, the plain one for everything else. */
export function Button({ plain = false, className = "", ...props }: Props) {
  return (
    <button
      {...props}
      className={`inline-flex min-h-12 items-center justify-center gap-3 rounded-full px-6 font-semibold disabled:bg-mist disabled:text-muted ${
        plain ? "bg-white ring-1 ring-ink/15 ring-inset hover:bg-mist" : "bg-sun hover:bg-sun-deep"
      } ${className}`}
    />
  );
}
