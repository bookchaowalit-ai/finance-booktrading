import Button from '@/components/ui/Button';

/** Says that saved data could not be loaded, so nobody takes it for an empty list. */
export default function LoadFailed({ onRetry }: { onRetry: () => void }) {
  return (
    <div role="alert" className="flex flex-wrap items-center justify-between gap-3 p-4 rounded-lg border border-red-300 bg-red-50 text-red-800 dark:border-red-700 dark:bg-red-900/30 dark:text-red-200">
      <p>Your saved data could not be loaded.</p>
      <Button variant="ghost" onClick={onRetry}>Try again</Button>
    </div>
  );
}
