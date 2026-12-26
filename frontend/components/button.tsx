import { Icon, type IconName } from "./icon";

type Props = React.ComponentProps<"button"> & { plain?: boolean };

/** The yellow button is for the main step on a screen, the plain one for everything else. */
export function Button({ plain = false, className = "", ...props }: Props) {
  return (
    <button
      {...props}
      className={`press inline-flex min-h-12 items-center justify-center gap-2 rounded-full px-5.5 font-semibold disabled:bg-ink/5 disabled:text-muted ${
        plain ? "bg-ink/7 hover:bg-ink/11" : "bg-sun hover:bg-sun-deep"
      } ${className}`}
    />
  );
}

type IconButtonProps = React.ComponentProps<"button"> & {
  icon: IconName;
  label: string;
  size?: number;
};

export function IconButton({ icon, label, size, className = "", ...props }: IconButtonProps) {
  return (
    <button
      type="button"
      {...props}
      aria-label={label}
      title={label}
      className={`press grid size-11 shrink-0 place-items-center rounded-full ${className}`}
    >
      <Icon name={icon} size={size} />
    </button>
  );
}
