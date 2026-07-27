import { redirect } from 'next/navigation';

/**
 * The tutor interface lives at /tutor. The root used to render a
 * screen-capture-only demo, which left anyone landing on the site with a page
 * that could not talk, so it now sends visitors to the real thing. The old
 * demo is still available at /capture-demo.
 */
export default function RootPage() {
  redirect('/tutor');
}
