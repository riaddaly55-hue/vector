# Studio item G: hologram moved by hand

Open a design in the studio and choose "Hologram". The design is drawn as light over your camera picture. Nothing starts by
itself: the camera needs the button "Allow and start camera", and the red badge with "Stop camera" stays on top while it runs.
Without a camera the mouse does the same (drag, Shift and drag, wheel, click).

| Gesture | What it does |
|---|---|
| open palm, raised and held 0.8 s | takes control; before that no gesture does anything |
| pinch and move | turn |
| pinch with both hands | size and tilt |
| closed fist | carry |
| two fingers, left and right | play the motion forwards and back |
| point and hold | name the part and light it up |
| open palm, swipe right | take apart, or together again |
| open palm, swipe left | back to the start |
| both palms open, held 1 s | gives control back |

**Changed after the first review (3/5), 2026-12-28.** The view no longer breaks when React mounts it twice (development
server). Ordinary movements no longer count as commands: an open hand that moves aside, the hand coming back after a swipe
(soon or late), a hand whose two-finger gesture has ended, a hand far away. Control ends after eight seconds without a known
gesture, even when a hand rests in the picture. Two fists carry as far as they went. A clear pinch or fist counts from its second
picture (67 ms at 30 pictures a second), an unclear one from the fourth. The shown delay runs from the camera's picture to the
drawn hologram; this confirmation and the smoothing of the hand (15 to 70 ms, more when slow) come on top. A stalled tracker is
noticed after 5 s and the camera goes off. Consent given here is not carried over to the perception view.
**The film, pictures and numbers below are from before these changes** and have to be taken again.

| Minimum of the directive | Result |
|---|---|
| at least 6 gestures | 8, all recognised from camera pictures in the film below |
| false triggers measured | locked: 0 takeovers in 88 s of ordinary hands. in control: 1 wrong action in 64 s (a swipe seen while the picture changed) |
| hologram composited over the camera | yes: real geometry of the design (enclosure: 168,414 triangles), its motion and its parts |
| camera only on the owner's start, with an indicator | yes; no camera stream before consent, stream gone after stop; closing the view or leaving the tab stops it |
| Guardian | consent, start, stop, mode and the kind of each gesture are in the audit log; never a picture |
| at least 25 pictures a second tracked | **not shown yet**: see below |
| under 100 ms from hand to picture | **not shown yet**: see below |

**Speed.** The only computer here has no graphics card: one processor with four cores decodes the film, tracks the hands and
draws the hologram.

| Measured here, without a graphics card | Result |
|---|---|
| hand tracker alone, one hand | 29 ms a picture (median of 124), about 34 a second |
| hand tracker alone, two hands | 88 ms (median of 19) |
| everything together, 1280 × 720 | 9 to 10 pictures a second tracked, 235 ms from the camera's picture to the drawn hologram (95 % under 290 ms) |

So the two speed minimums are open until the view has run on a computer with a graphics card. The view shows both numbers itself,
at the bottom, while it runs. With a graphics card the tracker also uses it.

**How it was tested.** A film plays as the camera of a real browser. It is put together from photographs of real hands that are moved
over a plain background; no live person was filmed. The false-trigger film shows people with hands at the face, crossed arms, a
thumb up, hands held low, glasses in the hand and short open palms. The rules for a raised, near and upright hand were found with some of these pictures;
the others (a man on a beach with stretched arms, a man showing his hands, a finger pointing sideways, a woman holding glasses) were not used for it. Photographs: test pictures of Google MediaPipe (Apache 2.0) and, for the
pinching hand, HaGRID (CC BY-SA 4.0). Lighting, skin and cameras vary more in real life than in this film.

**Privacy.** Pictures stay in the page and its tracking thread. During the runs the browser sent 0 requests to other computers
and 0 pictures. MediaPipe's own usage reporting is removed when the program is built, also for the thread.

| Picture | What it shows |
|---|---|
| ![size](size.jpg) | pinch with both hands |
| ![motion](motion.jpg) | two fingers open the enclosure |
| ![part](part.jpg) | the pointed part has a name |
| ![apart](apart.jpg) | taken apart with a swipe |
| ![Arabic](arabic.jpg) | Arabic, turning with a pinch |

Film: [`gestures.mp4`](gestures.mp4), 25 s, recorded on the computer without a graphics card (that is why it stutters).
