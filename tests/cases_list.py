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
    # the notes of a tempo mark and of a rule for the rhythm are not music
    "tempo": (r"""\new Staff { \tempo "Allegro" 2 = 120 c''4 d'' \tempo 4. = 60 e'' f'' | \tempo \markup { \rhythm { 8[ 8] } = \rhythm { \tuplet 3/2 { 4 8 } } } g'' a'' b'' c''' }""",
              "C D E F G A B C", 0),
    # a tie that ends before the accidentals of its chord, and a natural with a sharp after a double sharp
    "tieacc": (r"""\new Staff { \key d \major <bis' eis''>2~ q | <eis' b' e'' gis''>2 r | \set Staff.extraNatural = ##t <bis' eis''>2 <bis' eis''>~ | <eis' bis' eis'' gis''>2 r | }""",
               "B♯ E♯ B♯ E♯ E♯ B E G♯ B♯ E♯ B♯ E♯ E♯ B♯ E♯ G♯", 0),
    "doublesharp": (r"""\new Staff { \key e \major \set Staff.extraNatural = ##t fisis''4 gis'' fis'' gis'' | cisis''8 b' cis'' b' <cisis'' cisis'''>4 <cis'' cis'''> | ces''4 beses' bes' a' }""",
               "F♯♯ G♯ F♯ G♯ C♯♯ B C♯ B C♯♯ C♯♯ C♯ C♯ C♭ B♭♭ B♭ A", 0),
    # a new key takes the whole old one away, and a natural of the first chord is not part of the key signature
    "newkey": (r"""\new Staff { \key g \major \set Staff.printKeyCancellation = ##f f''4 g'' f'' g'' | \key bes \major f''4 e'' b' c'' | \key d \major f'' c'' b' e'' | }
        \new Staff { \clef bass \key ees \major <bes c' e'!>4 <bes c' e'> <g bes ees'>2 | <aes! ees'>1 | <ees aes>2 r | }""",
               "F G F G F E B C F C B E B♭ C E B♭ C E G B♭ E♭ A♭ E♭ E♭ A♭", 0),
    # a tie under another voice with the same note
    "voices": (r"""\new Staff << { \time 4/4 s1 | g''1 } \\ { fis''1~ | fis''8 fis'' e'' dis'' e''2 } \\ { r4 b'8 a' f''! e'' fis'' e'' | s1 } >>""",
               "G F♯ F♯ F♯ E D♯ E B A F E F♯ E", 0),
    # a key signature of one sign after a dashed bar line
    "dashed": (r"""\new PianoStaff << \new Staff { \key bes \major \set Staff.printKeyCancellation = ##f \time 3/4 f''4 ees'' bes' \bar "!" \key g \major r4 fis'' c'' | fis'' e'' b' }
        \new Staff { \clef bass \key bes \major \set Staff.printKeyCancellation = ##f f4 ees bes, | \key g \major r4 r fis | e fis b, | } >>""",
               "F E♭ B♭ F♯ C F♯ E B F E♭ B♭ F♯ E F♯ B", 0),
    # a page with small notes only must not change how the small notes of the next page are read
    "smallpage": (r"""\new Staff { \magnifyMusic 0.7 { c''4 d'' e'' f'' | g'' f'' e'' d'' } \pageBreak c'' d'' e'' f'' | \magnifyMusic 0.7 { g''4 a'' b'' c''' } | c'' c'' c'' c'' }""",
                  "C D E F G F E D C D E F G A B C C C C C", 0),
    # the sign of an ornament and the natural of the next note are no key signature
    "ornament": (r"""\new PianoStaff << \new Staff { \key ees \major \time 2/4 f''8^\markup { \musicglyph "accidentals.flat" } e''! f''16^\markup { \musicglyph "accidentals.flat" } e''! f'' as'' | f''8 ees'' d'' c'' | f''4 c'' }
        \new Staff { \clef bass \key ees \major \time 2/4 f4 c' | as bes | f c } >>""",
                 "F E F E F A♭ F E♭ D C F C F C A♭ B♭ F C", 0),
    # the accidental of the first note, next in the order of the key signature before it
    "firstsign": (r"""\new PianoStaff << \new Staff { \key d \major \time 2/4 \omit Staff.TimeSignature \override Staff.KeySignature.space-alist.first-note = #'(fixed-space . 0.3) gis'4 a' | g'! d'' | a' g' }
        \new Staff { \clef bass \key d \major \omit Staff.TimeSignature \override Staff.KeySignature.space-alist.first-note = #'(fixed-space . 0.3) \time 2/4 e4 a | b g | fis e } >>""",
                  "G♯ A G D A G E A B G F♯ E", 0),
    # one flat takes the place of two sharps, though the first note has a sharp of its own
    "oneflat": (r"""\new PianoStaff << \new Staff { \set Staff.printKeyCancellation = ##f \key d \major \time 3/4 fis''4 cis'' a' \bar "||" \key f \major fis''! c'' bes' | f''! c'' a' }
        \new Staff { \clef bass \set Staff.printKeyCancellation = ##f \key d \major \time 3/4 d4 fis a \key f \major a bes c' | f a c' } >>""",
                "F♯ C♯ A F♯ C B♭ F C A D F♯ A A B♭ C F A C", 0),
    # left-hand chords high above their staff, where the ledger lines of both staves are at the same heights
    "highchord": (r"""\new PianoStaff \with { \override StaffGrouper.staff-staff-spacing = #'((basic-distance . 10) (minimum-distance . 10) (padding . -20) (stretchability . 0)) } <<
        \new Staff { \time 4/4 c'''4 b'' a'' g'' | c' a <a c'> g | f'' e'' d'' c'' } \new Staff { \clef bass \time 4/4 \stemUp <d' d''>4 <f' b' d''> <d' f' c''> <c' g'> | \stemDown c, d, e, f, | <e' b'> a <g' b'> d } >>""",
                  "C B A G C A A C G F E D C D D F B D D F C C G C D E F E B A G B D", 0),
    # a stem from one outer staff line to the other is no bar line: the sign before it still counts after it
    "stemlines": (r"""\new PianoStaff << \new Staff { \time 4/4 c''4 fis' a' fis' | d'' fis' g' fis' } \new Staff { \clef bass \time 4/4 \override Stem.thickness = #2.6 \override NoteHead.stem-attachment = #'(1 . 0)
        cis4 bes, \once \override Stem.length = #8 g, bes, | cis \once \override Stem.length = #8 g, cis d } >>""",
                  "C F♯ A F♯ D F♯ G F♯ C♯ B♭ G B♭ C♯ G C♯ D", 0),
}
