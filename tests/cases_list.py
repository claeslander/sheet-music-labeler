"""Small scores that each hold one thing the exact reader once got wrong: name -> (LilyPond music, the right names,
staff by staff and page by page, how many of them are doubtful)."""

CASES = {
    # accidentals end at the barline, on staves of any size
    "barlines": (r"""\new PianoStaff << \new Staff { \time 2/4 cis''4 c''! | c'' fis'' | f''! g'' | bes' a' | b' cis'' | c''! d'' \bar "|." }
        \new Staff { \clef bass \time 2/4 es4 e! | e as | a! g | fis g | f! es | e! d } >>""",
                 "C♯ C C F♯ F G B♭ A B C♯ C D E♭ E E A♭ A G F♯ G F E♭ E D", 0),
    # alto, tenor and soprano clefs, also in the middle of a line
    "cclefs": (r"""<< \new Staff { \clef alto c'4 d' e' f' | \clef tenor c' b a g | \clef treble c'' d'' e'' f'' }
        \new Staff { \clef soprano c'4 e' g' c'' | \clef alto g a b c' | \clef bass c d e f } >>""",
               "C D E F C B A G C D E F C E G C G A B C C D E F", 0),
    # hairpins that end between and on the staff lines do not hide the staff
    "hairpins": (r"""\new PianoStaff << \new Staff { \override Hairpin.Y-offset = #0.4 \override DynamicLineSpanner.staff-padding = ##f
          \override DynamicLineSpanner.outside-staff-priority = ##f \override Hairpin.outside-staff-priority = ##f \override DynamicLineSpanner.Y-offset = #0
          c''4\< d'' e'' f'' | g'' a'' b'' c'''\! } \new Staff { \clef bass c4 d e f | g a b c' } >>""",
                 "C D E F G A B C C D E F G A B C", 0),
    # one bar on every line: its only barline comes after the last note, and nothing is in doubt
    "onebar": (r"""\new Staff { \time 4/4 cis''8 d'' c''! d'' cis'' d'' e'' cis'' \break c''! d'' es'' d'' c'' es'' d'' c'' \break e''! fis'' g'' fis'' e'' d'' c'' fis'' \bar "|." }""",
               "C♯ D C D C♯ D E C♯ C D E♭ D C E♭ D C E F♯ G F♯ E D C F♯", 0),
    # no barlines at all: how long an accidental lasts is a guess, so it is marked
    "unbarred": (r"""\new Staff { \cadenzaOn c''4 cis'' d'' cis'' e'' f'' \bar "" }""", "C C♯ D C♯ E F", 1),
    # a natural after a thick repeat line cancels the key
    "repeat": (r"""\new Staff { \key g \major fis''4 g'' a'' fis'' \bar ":..:" \key c \major f'' g'' a'' f'' | f'' e'' d'' c'' \bar "|." }""",
               "F♯ G A F♯ F G A F F E D C", 0),
    # a tie from a chord with heads on both sides of its stem keeps the accidental
    "ties": (r"""\new Staff { \key b \major <gis' a'! b'>2 <gis' a' b'>~ | <gis' a' b'>2 <gis' a' b'> | }""",
             "G♯ A B G♯ A B G♯ A B G♯ A B", 0),
    # an accidental at the start of a bar is no key signature
    "nokey": (r"""\new PianoStaff << \new Staff { fis''4 g'' a'' f''! | bes'4 a' b'! c'' | <fis'' a'' cis'''>4 f''! g'' f'' | f'' b' f'' b' }
        \new Staff { \clef bass g4 fis g f! | fis g f! g | bes, a, b,! c | f b, f b, } >>""",
              "F♯ G A F B♭ A B C F♯ A C♯ F G F F B F B G F♯ G F F♯ G F G B♭ A B C F B F B", 0),
    # accidentals far left of a wide chord, with its spread sign in between
    "farsigns": (r"""\new Staff { \time 2/4 <des' f' aes' ces'' ees'' ges''>2\arpeggio | <dis' fis' ais' cis'' eis'' gis''>\arpeggio | <d'! f'! a'! c''! e''! g''!>\arpeggio | }""",
                 "D♭ F A♭ C♭ E♭ G♭ D♯ F♯ A♯ C♯ E♯ G♯ D F A C E G", 0),
    # grace notes on a page of mostly small notes, after a page of normal ones
    "tinygrace": (r"""\new Staff { c''4 d'' e'' f'' \pageBreak \magnifyMusic 0.7 { \grace d''8 g''4 f'' e'' d'' | \grace { cis''16 e'' } g''4 f'' e'' d'' } }""",
                  "C D E F D G F E D C♯ E G F E D", 0),
    # a page with small notes only must not change how the small notes of the next page are read
    "smallpage": (r"""\new Staff { \magnifyMusic 0.7 { c''4 d'' e'' f'' | g'' f'' e'' d'' } \pageBreak c'' d'' e'' f'' | \magnifyMusic 0.7 { g''4 a'' b'' c''' } | c'' c'' c'' c'' }""",
                  "C D E F G F E D C D E F G A B C C C C C", 0),
}
