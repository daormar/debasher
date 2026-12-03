interface Props<T extends string> {
  // The name of the group of radio buttons.
  name: string;
  choices: { value: T; label: string; description: string }[];
  value: T;
  onChange: (value: T) => void;
}

// A choice among a few values, each with what it means below its label.
export default function RadioChoices<T extends string>({ name, choices, value, onChange }: Props<T>) {
  return choices.map(choice => (
    <label
      key={choice.value}
      style={{ display: "flex", alignItems: "flex-start", gap: 6, fontSize: 14 }}
    >
      <input
        type="radio"
        name={name}
        value={choice.value}
        checked={value === choice.value}
        onChange={() => onChange(choice.value)}
      />
      <span>
        {choice.label}
        <span style={{ display: "block", color: "#666", fontSize: 12 }}>
          {choice.description}
        </span>
      </span>
    </label>
  ));
}
