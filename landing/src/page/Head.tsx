import { useSeen } from './motion';

/** A heading that comes up quietly once it is in view. */
export function Head({ a, b, breaks, as: Tag = 'h2', className = '' }: { a: string; b?: string; breaks?: boolean; as?: 'h1' | 'h2'; className?: string }) {
  const [ref, seen] = useSeen<HTMLHeadingElement>(0.3);
  return <Tag ref={ref} className={`head ${className} ${seen ? 'is-seen' : ''}`}>{a}{b && <>{breaks ? <span className="head-line">{b}</span> : <> {b}</>}</>}</Tag>;
}
