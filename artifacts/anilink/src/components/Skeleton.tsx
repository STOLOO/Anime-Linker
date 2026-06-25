export function SkeletonCard() {
  return (
    <div className="skeleton-card">
      <div className="skeleton skeleton-poster" />
      <div className="skeleton skeleton-title" />
      <div className="skeleton skeleton-subtitle" />
    </div>
  );
}

export function SkeletonGrid({ count = 8 }: { count?: number }) {
  return (
    <div className="anime-grid">
      {Array.from({ length: count }).map((_, i) => (
        <SkeletonCard key={i} />
      ))}
    </div>
  );
}

export function SkeletonDetail() {
  return (
    <div className="detail-skeleton">
      <div className="skeleton skeleton-hero" />
      <div className="detail-body">
        <div className="skeleton skeleton-h2" />
        <div className="skeleton skeleton-text" />
        <div className="skeleton skeleton-text" style={{ width: "80%" }} />
        <div className="skeleton skeleton-text" style={{ width: "60%" }} />
      </div>
    </div>
  );
}

export function SkeletonList({ count = 5 }: { count?: number }) {
  return (
    <div className="list-stack">
      {Array.from({ length: count }).map((_, i) => (
        <div key={i} className="list-item-skeleton">
          <div className="skeleton skeleton-thumb" />
          <div className="list-item-info">
            <div className="skeleton skeleton-title" />
            <div className="skeleton skeleton-subtitle" />
          </div>
        </div>
      ))}
    </div>
  );
}
