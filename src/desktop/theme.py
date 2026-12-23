"""Global CSS and styling helpers for the NiceGUI desktop app."""
from nicegui import ui


def apply_global_styles() -> None:
    ui.add_head_html("""
    <style>
        @font-face {
            font-family: 'Cinzel';
            src: url('/assets/fonts/Cinzel.ttf') format('truetype');
        }

        body, .q-page {
            background-color: #000000 !important;
            color: #ffffff !important;
        }

        .nicegui-content { background: #000000 !important; }

        /* Let each view fill the window: without this the sub-pages box shrinks to its content, so a
           view's flex: 1 parts (the character sheet's tab content) collapse to a sliver. */
        .nicegui-content:has(> .nicegui-sub-pages), .nicegui-sub-pages { flex: 1 1 auto; width: 100%; }
        /* ...and never taller than the window: a flex item's min-height defaults to its content's
           height, so without min-height: 0 these grow with a long view (a 31x31 battle map) instead of
           handing the view a bounded height, and the view's own overflow-y: auto box never scrolls
           (the views that fill the window set body to overflow: hidden). */
        .nicegui-content:has(> .nicegui-sub-pages), .nicegui-sub-pages { min-height: 0; }

        /* Scrollbar */
        ::-webkit-scrollbar { width: 6px; }
        ::-webkit-scrollbar-track { background: #000; }
        ::-webkit-scrollbar-thumb { background: #333; border-radius: 3px; }

        /* Reusable classes */
        .cinzel         { font-family: 'Cinzel', serif !important; }
        .dnd-card       { background: #111111; border: 1px solid #2a2a2a; border-radius: 8px; }
        .dnd-card-dark  { background: #1e1e1e; border: 1px solid #333333; border-radius: 8px; }
        .text-dim       { color: #888888 !important; }
        .text-dimmer    { color: #555555 !important; }
        .text-red-accent{ color: #cc2222 !important; }

        /* Tab active indicator */
        .tab-active { background: #1e1e1e; border: 1px solid #333; border-radius: 6px; }

        /* Stat bar */
        .stat-bar { height: 6px; border-radius: 3px; background: #2a2a2a; }
        .stat-bar-fill { height: 100%; border-radius: 3px; background: #cc2222; }

        /* Buttons. In the first of NiceGUI's CSS layers, because among !important rules the earliest
           layer wins: outside a layer these lose to Quasar's own colours and every button is blue. */
        @layer theme {
            .dnd-btn {
                background: #1e1e1e !important;
                color: white !important;
                border: 1px solid #333 !important;
                border-radius: 6px !important;
            }
            .dnd-btn:hover { border-color: #cc2222 !important; }
            .dnd-btn-ghost {
                background: transparent !important;
                color: #888888 !important;
                border: 1px solid transparent !important;
            }
            .dnd-btn-ghost:hover { color: #cccccc !important; }
        }

        /* The manuscript: Tailwind's reset and NiceGUI's sizes make headings page-sized. */
        .manuscript h1, .manuscript h2, .manuscript h3 {
            font-size: 17px; line-height: 1.3; font-weight: bold; margin: 10px 0 6px; color: #cc2222;
        }
        .manuscript p { margin: 0 0 10px; }
    </style>
    """)
