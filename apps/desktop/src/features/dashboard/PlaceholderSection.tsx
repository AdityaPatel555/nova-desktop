import { Card } from '@/components/ui/card';
import { Badge } from '@/components/ui/badge';

interface PlaceholderSectionProps {
  title: string;
  milestone: string;
  description: string;
}

export function PlaceholderSection({
  title,
  milestone,
  description,
}: PlaceholderSectionProps) {
  return (
    <Card className="p-6">
      <div className="flex items-center justify-between">
        <h2 className="text-base font-semibold text-zinc-100">{title}</h2>
        <Badge tone="neutral">Planned for {milestone}</Badge>
      </div>
      <p className="mt-2 text-sm text-zinc-400">{description}</p>
    </Card>
  );
}
