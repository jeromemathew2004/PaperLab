export function UserMessage({ text }: { text: string }) {
  return (
    <div className="flex justify-end">
      <div className="max-w-[85%] rounded-xl bg-verified/10 px-4 py-2.5 text-[15px] leading-relaxed text-ink">
        {text}
      </div>
    </div>
  );
}
