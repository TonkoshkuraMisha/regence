// --- FILE: frontend/src/components/nav/PageHead.tsx ---
// The head links of the page a search engine reads (task 48.25): the canonical address, the hreflang alternates and
// noindex for the player's own pages, from the pure rules of pageLinks.ts for the address the router shows, on this
// site's own origin. React 19 puts the <link> and <meta> rendered here into the document head and takes them out when
// the address changes. Rendered once, by App.tsx.

import {useLocation} from 'react-router-dom';
import {NOINDEX, pageLinks} from './pageLinks';

export function PageHead() {
    const {pathname, search} = useLocation();
    const links = pageLinks(window.location.origin, pathname, search);
    return (
        <>
            <link rel="canonical" href={links.canonical}/>
            {links.alternates.map(({hreflang, href}) => (
                <link key={hreflang} rel="alternate" hrefLang={hreflang} href={href}/>
            ))}
            {links.noindex && <meta name="robots" content={NOINDEX}/>}
        </>
    );
}
