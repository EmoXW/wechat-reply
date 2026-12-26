# AIChat visual system

Visual-only revision. Existing service control, routing, API endpoints, model/provider/relay settings and user-facing copy are preserved.

| Token | Value |
| --- | --- |
| Sidebar | #F5F6F8 over native ultra-thin material |
| Workspace | #FAFAFA |
| Cards | #FFFFFF |
| Divider | #E5E7EB |
| Card border | #EBECEF, 1 logical pixel |
| Primary text | #20252B |
| Secondary text | #7A8089 |
| Accent | #10B981 |
| Hero | #0B261E → #103A2D |
| Hero radius / height | 16 / 190 pt (previously 252 pt) |
| Card radius | 12 pt |
| Icon stroke | 1.5 pt native / 1.5 CSS px web |

`DesignSystem.swift` owns the shell tokens, round-ended line icons, restrained card hover, frosted Hero buttons and dotted glow surface. `Assets/MessageFlow.html` is a decorative HTML/CSS-only glass message flow: local file, no scripts, no network, no hit testing or accessibility noise. Original project artwork remains the app icon.

The setup list becomes visually quieter and more compact when its existing three completion conditions are all true. No fold interaction or extra step was introduced. All text remains present. The former sidebar English subtitle is retained in a smaller, quieter treatment.

The final block in `panel/ui/style.css` applies the same surfaces, borders, icon strokes and spacing to the embedded panel without changing layout breakpoints, form names, routes, visibility rules or event handlers. Standalone-browser dark mode and reduced-motion behavior remain supported.

`Preview.swift` renders only the application's own offscreen view tree using isolated placeholder status, without launching services or reading live accounts. It supports `--complete`, `--compact`, `--settings` and `--logs`. The Hero's local WebKit content is captured from its own view and composited into the preview bitmap. No desktop screen capture is used.
