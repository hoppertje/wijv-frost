import { helpSections } from "../strings";

/** Uitleg (spec §6.5): static help text from strings.ts. */
export function HelpPage() {
  return (
    <div class="page-wide help">
      {helpSections.map((s) => (
        <section key={s.title}>
          <h3>{s.title}</h3>
          {s.paragraphs.map((p, i) => (
            <p key={i}>{p}</p>
          ))}
        </section>
      ))}
    </div>
  );
}
