# M1 propulsion and flight: evidence

Simulations and calculations, not flight tests. Methods and accuracy: `docs/flight.md`.

| File | Shows |
|---|---|
| `before.jpg` | the HUD before the workspace opens |
| `quad_waypoints.jpg` | quadrotor, PID on the EKF estimate, four waypoints |
| `quad_motor_out.jpg` | motor 1 fails at 10 s; the quadrotor hits the ground at 14.2 s |
| `hex_motor_out.jpg` | hexarotor (PPNNPN), the same failure; it stays in control |
| `propeller.jpg`, `hover.jpg`, `turbojet.jpg` | the calculators |
| `hud_run.txt` | the text of every run, from a headless browser against the try server |

Numbers from `hud_run.txt`: quadrotor final position error 0.18 m; hexarotor with one motor out
0.18 m (PID) and 0.34 m (LQR); position-estimate error 0.14-0.16 m RMS against GPS noise of 0.5 m
per axis. Each is a single run with a fixed noise seed.
