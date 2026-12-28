"""Where the useful values sit inside tool outputs, for the planning prompt.

Many tools declare ``result`` as ``any`` in their output schema, so a planner had to guess
paths (observed live: ``displacements[1].uy`` where displacements are keyed by node id).
Each entry is a list of ``(path, note)`` pairs. A path is written for the example in
``EXAMPLES`` and ``tests/test_result_shapes.py`` runs every example through the real tool
and resolves every path, so these hints cannot drift from what the tools return.
Placeholders in notes (``<node id>``) say which segment depends on the arguments.
"""

from __future__ import annotations

from typing import Any

_TEXT = ("text", "the result in one paragraph with its key numbers: put {sN.text} in the answer")

RESULT_SHAPES: dict[str, list[tuple[str, str]]] = {
    "forge.design": [
        ("data.count", "action library: number of catalogue parts"),
        (
            "data.parts[0].id",
            "component id; also name, family, dims, mass_g, source. Action build instead "
            "returns data.counts (parts, solids, joints, motors, fasteners, triangles), "
            "data.mass_g, data.joints[i] (lower_deg, upper_deg, axis, driver) and data.bom[i] "
            "(item, qty, unit_mass_g, kind); forge.render adds data.render.seconds and "
            "data.files.png / data.files.mp4",
        ),
    ],
    "forge.body": [
        ("data.shoulder_moment_nm", "action shoulder_load: static gravity moment, N·m"),
        ("data.parts[0].moment_nm", "per part (upper_arm, forearm, hand, payload)"),
        (
            "data.note",
            "generic-model note. Other actions: segments → data.segments[i] with "
            "segment, mass_kg, length_m, com_from_proximal_m, inertia_cm_kg_m2; rom → "
            "data.ranges[i].typical_max_deg; pose → data.com_m [x, z] and "
            "data.com_height_fraction; reach → data.max_reach_m",
        ),
    ],
    "forge.materials": [
        ("data.material.density_kg_m3", "action get: typical density, kg/m³"),
        ("data.material.youngs_modulus_gpa", "GPa (may be null)"),
        ("data.material.yield_strength_mpa", "MPa (may be null)"),
        ("data.material.source_text", "cited source"),
    ],
    "forge.cad_assembly": [
        ("verdict", "'verified' when every check passed"),
        ("data.mass_properties.mass_kg", "assembly mass"),
        ("data.parts.bar_a.mass_properties.mass_kg", "per part, keyed by <instance name>"),
        ("data.joints[0].child", "one entry per joint"),
        ("artifacts[0].name", "STEP file name (download from the artifact store)"),
    ],
    "forge.fea": [
        ("verdict", "'verified' when every check passed (incl. the closed-form reference)"),
        (
            "data.max_displacement_mm",
            "static: largest displacement, mm (modal runs give data.frequencies_hz, a list in Hz)",
        ),
        ("data.max_von_mises_away_from_supports_mpa", "static: peak stress outside supports"),
        ("data.safety_factor_yield", "static: yield strength / that peak (may be null)"),
        ("data.reference.difference_pct", "difference from the closed form, % (may be null)"),
        ("data.mesh.nodes", "mesh size"),
    ],
    "forge.drawing": [
        ("verdict", "'verified' when the views have the size of the solid"),
        ("data.holes[0].diameter", "first hole, mm"),
        ("data.sheets", "number of sheets"),
        ("artifacts[0].name", "file name of the drawing"),
    ],
    "machine.studio": [
        ("text", "mass, time and how many checks are met, in words"),
        ("data.ok", "true when every check is met"),
        ("data.mass_kg", "mass of the arm, kg"),
        ("data.drive.ratio", "gear ratio the motors need"),
    ],
    "machine.arm": [
        ("text", "size, mass, cost and how many checks are met, in words"),
        ("data.ok", "true when every check is met"),
        ("data.mass_kg", "whole arm with battery, kg"),
        ("data.cost_usd", "rough cost of the parts, USD"),
        ("data.design.height_mm", "height of the link bars, mm"),
        ("data.design.thick_mm", "thickness of the link bars, mm"),
    ],
    "forge.make": [
        ("text", "problems, time and cost in words"),
        ("data.can_be_made", "true when no problem was found"),
        ("data.cost_usd", "rough cost of one part, USD"),
        ("data.minutes", "rough time of one part, minutes"),
    ],
    "forge.slice": [
        ("verdict", "'verified' when the sliced layers match the solid"),
        ("data.seconds", "printing time, s"),
        ("data.grams", "plastic, g"),
        ("data.layers", "number of layers"),
    ],
    "forge.mill": [
        ("verdict", "'verified' when the simulated paths leave exactly the part"),
        ("data.seconds", "machining time, s"),
        ("data.rpm", "spindle speed, 1/min"),
        ("data.feed_mm_min", "feed, mm/min"),
        ("data.left_mm3", "material left in corners and places not cut, mm³"),
    ],
    "forge.circuit": [
        ("verdict", "'verified' when every check passed (also no part above its limit)"),
        ("data.measured.mean", "time, dc: mean voltage of the output node, V"),
        ("data.measured.ripple", "time: ripple at the end, V"),
        ("data.high_edge_hz", "frequency: 3 dB less above this, Hz (may be null)"),
        ("data.stress[0].amps_rms", "time, dc: current of the first part, A"),
    ],
    "forge.board": [
        ("verdict", "'verified' when the finished files passed every check"),
        ("data.size_mm[0]", "length of the board, mm"),
        ("data.parts", "number of parts"),
        ("data.track_mm", "length of all traces, mm"),
    ],
    "forge.firmware": [
        ("verdict", "'verified' when the program passed every check on the simulated chip"),
        ("data.flash", "size of the program, bytes"),
        ("data.load", "longest step as a share of the time between samples"),
        ("data.end", "value at the end, sensor units (not for monitor)"),
    ],
    "forge.optimize": [
        ("verdict", "'verified' when every check passed (incl. the benchmark reference)"),
        (
            "data.objective.value",
            "optimum: weight (truss), compliance (topology; data.volume_fraction is the "
            "material fraction) or the size in mm (fea_sizing; data.runs lists each FEA run)",
        ),
        ("data.areas", "truss: optimal member areas, in member order"),
        ("data.reference.difference_pct", "difference from the published optimum, % (or null)"),
    ],
    "forge.multibody": [
        ("verdict", "'verified' when every check passed (incl. the independent reference)"),
        (
            "data.max_position_error_m",
            "slider_crank: max piston error vs the closed form, m. Other results: pendulum → "
            "data.runs[i].period_s and exact_period_s; double_pendulum → "
            "data.energy_drift_rel.mujoco and data.sensitivity.lyapunov_estimate_per_s; "
            "arm_statics → data.torques[i].mujoco_nm and hand_nm; simulate → data.final_q "
            "{joint: deg or m} and data.max_abs_tau; statics → data.holding_torques {joint: "
            "N·m}; export → data.model (the spec the digital twin loads) and data.mjcf",
        ),
        ("data.reference.computed", "the compared value (data.reference.expected: reference)"),
        ("data.checks[0].status", "one entry per check"),
    ],
    "flight.propeller": [
        _TEXT,
        ("data.static.thrust_n", "static thrust, N"),
        ("data.static.power_w", "static shaft power, W"),
    ],
    "flight.hover": [
        _TEXT,
        ("data.electrical_power_w", "electrical hover power, W"),
    ],
    "flight.turbojet": [_TEXT],
    "flight.brayton": [
        _TEXT,
        ("data.efficiency", "thermal efficiency, 0-1"),
    ],
    "flight.design": [
        _TEXT,
        ("data.mass.takeoff_kg", "take-off mass, kg (data.mass.closed is false if it diverges)"),
        ("data.mass.hover_electrical_w", "hover power, W"),
        ("data.mass.battery_kg", "battery mass, kg"),
        ("data.redundancy.cases[0].hover_heading_free", "single motor failures that keep hover"),
    ],
    "flight.simulate": [
        _TEXT,
        ("data.summary.in_control", "true only when the vehicle stayed in control"),
        ("data.summary.on_target", "true when it also ended at its last waypoint"),
        ("data.summary.final_error_m", "final position error, m"),
        ("data.vehicle.mass_kg", "simulated mass; pass design = the flight.design arguments"),
    ],
    "flight.vtol": [
        _TEXT,
        ("data.summary.completed", "true when the mission was completed"),
        ("data.summary.max_height_error_m", "largest height error in forward flight, m"),
        ("data.summary.energy_wh", "energy used, Wh"),
    ],
    "actuator.motor": [
        _TEXT,
        ("data.nominal.torque_nm", "continuous torque, N·m"),
        ("data.characteristics.no_load_rpm", "no-load speed, rpm"),
        ("data.load.speed_rpm", "speed at the given load, rpm"),
        ("data.load.current_a", "current at the given load, A"),
    ],
    "actuator.servo": [
        _TEXT,
        ("data.size.ok", "true when voltage, heat and speed are within the motor's limits"),
        ("data.size.peak_motor_torque_nm", "peak motor torque, N·m"),
        ("data.size.rms_current_a", "RMS current, A"),
    ],
    "actuator.gear_pair": [
        _TEXT,
        ("data.min_safety", "smallest of the four safety factors"),
        ("data.gears[0].SF", "root bending safety of the pinion ([1]: wheel; SH: pitting)"),
        ("data.geometry.center_distance", "centre distance, mm"),
    ],
    "actuator.planetary": [
        _TEXT,
        ("data.ratio", "input speed / output speed"),
        ("data.efficiency", "0-1"),
        ("data.assembles", "true when equally spaced planets can be assembled"),
    ],
    "actuator.cycloidal": [
        _TEXT,
        ("data.ratio", "negative: the output turns backwards"),
        ("data.pin_pressure_mpa", "largest contact pressure at a ring pin, MPa"),
    ],
    "actuator.harmonic": [
        _TEXT,
        ("data.life_h", "wave-generator bearing life, h"),
        ("data.average_torque_nm", "cubic mean torque, N·m"),
    ],
    "actuator.ball_screw": [
        _TEXT,
        ("data.torque_nm", "drive torque, N·m"),
        ("data.life_h", "L10 life, h"),
        ("data.checks.critical_speed", "true when the speed is permissible"),
    ],
    "actuator.lead_screw": [
        _TEXT,
        ("data.raise_nm", "torque to raise the load, N·m"),
        ("data.self_locking", "true when the thread holds the load"),
    ],
    "actuator.belt": [
        _TEXT,
        ("data.safety", "allowable / (effective tension × service factor)"),
        ("data.belt_length_mm", "belt length, mm"),
    ],
    "actuator.series_elastic": [
        _TEXT,
        ("data.torque_bandwidth_hz", "torque bandwidth, Hz"),
    ],
    "actuator.shaft": [
        _TEXT,
        ("data.min_goodman", "smallest fatigue safety factor"),
        ("data.max_deflection_mm", "largest deflection, mm"),
    ],
    "actuator.bearing": [
        _TEXT,
        ("data.L10_h", "basic life, h"),
        ("data.life_h", "life at the given reliability and lubrication, h"),
    ],
    "actuator.element": [_TEXT],
    "robot.kinematics": [
        _TEXT,
        ("data.position_m[0]", "tool x, m; [1] is y, [2] is z"),
        ("data.rpy_deg[0]", "tool roll, degrees; [1] pitch, [2] yaw"),
        ("data.manipulability", "distance from a singularity (0 = singular)"),
        ("data.near_singular", "true when stretched, folded or otherwise singular"),
        ("data.solutions[0]", "first posture reaching the target, degrees / metres"),
    ],
    "robot.workspace": [
        _TEXT,
        ("data.max_reach_m", "largest distance of the tool from the foot of the base, m"),
        ("data.horizontal_reach_m", "largest sideways reach, m"),
        ("data.volume_m3", "volume the tool can cover, m³"),
    ],
    "robot.trajectory": [
        _TEXT,
        ("data.duration_s", "duration, s"),
        ("data.peak_tool_speed_m_s", "largest tool speed, m/s"),
        ("data.within_limits", "true when the joints can follow"),
    ],
    "robot.plan": [
        _TEXT,
        ("data.duration_s", "duration, s"),
        ("data.min_clearance_m", "smallest distance to anything on the way, m (may be null)"),
    ],
    "robot.cell": [
        _TEXT,
        ("data.cycle_s", "time to assemble everything, s"),
        ("data.cycles_per_hour", "throughput"),
        ("data.min_robot_gap_m", "smallest distance between two robots, m"),
    ],
    "sensor.library": [_TEXT, ("data.parts[0].key", "key of the first part, for part=")],
    "sensor.camera": [
        _TEXT,
        ("data.fov_deg.horizontal", "field of view, degrees; also vertical, diagonal"),
        ("data.gsd_mm", "size of one pixel on the scene, mm"),
        ("data.snr_db", "signal to noise ratio, dB"),
    ],
    "sensor.thermal": [
        _TEXT,
        ("data.netd_mk", "noise-equivalent temperature difference, mK"),
        ("data.ranges_m.detection", "detection range, m; also recognition, identification"),
        (
            "data.library[0].name",
            "every thermal camera of the library for this target, farthest first, with "
            "recognition_m, detection_m and identification_m; one call without part answers "
            "'which camera can …'",
        ),
    ],
    "sensor.range": [_TEXT, ("data.max_range_m", "largest distance, m (not for tof)")],
    "sensor.environment": [_TEXT],
    "sensor.imu": [
        _TEXT,
        ("data.rms_deg.kalman", "attitude error of the Kalman filter, degrees RMS"),
    ],
    "sensor.fuse": [
        _TEXT,
        ("data.sd_m", "standard deviation; one number when readings were given"),
    ],
    "sensor.calibrate": [_TEXT, ("data.simulated", "true when no measured data was given")],
    "sensor.diagnostics": [
        _TEXT,
        ("data.tones.outer_race", "bearing outer race frequency, Hz (kind bearing)"),
    ],
    "sensor.choose": [
        _TEXT,
        ("data.fitting", "how many sensors fit"),
        ("data.sensors[0].key", "best sensor, for part="),
        ("data.sensors[0].error", "its error"),
    ],
    "sensor.budget": [
        _TEXT,
        ("data.expanded", "error at 95 %, in the unit of the reading"),
        ("data.combined_sd", "one standard deviation"),
    ],
    "sensor.filter": [
        _TEXT,
        ("data.signal_delay_ms", "delay of the wanted signal, ms"),
        ("data.noise_left", "share of white noise left"),
    ],
    "sensor.coverage": [
        _TEXT,
        ("data.share", "share of the free area covered, 0 to 1"),
        ("data.blind_m2", "area not covered, m²"),
    ],
    "headset.optics": [
        _TEXT,
        ("data.fov_deg.horizontal", "field of view, degrees; also vertical, diagonal"),
        ("data.pixels_per_degree", "sharpness of the display behind the optics"),
        ("data.eyebox.wide_mm", "width in which the eye sees the whole picture, mm"),
        ("data.light.to_eye_nits", "brightness at the eye, cd/m²"),
    ],
    "headset.display": [
        _TEXT,
        ("data.displays[0].name", "displays, fitting ones first, least power first"),
        ("data.displays[0].fits", "true when sharp enough, bright enough and a lens exists"),
    ],
    "headset.overlay": [
        _TEXT,
        ("data.budget.total_px", "misplacement of a drawing, pixels"),
        ("data.view.rms_px", "misplacement in the simulated head movement, pixels"),
    ],
    "headset.track": [
        _TEXT,
        ("data.rms_deg.fused", "head angle error of the Kalman filter, degrees"),
        ("data.late_deg.predicted", "angle behind after the delay, with prediction, degrees"),
    ],
    "headset.speaker": [
        _TEXT,
        ("data.box.resonance_hz", "resonance in the box, Hz; also f3_hz, sensitivity_db"),
        ("data.speech_level_db", "lowest level over 300 to 3400 Hz, dB"),
    ],
    "headset.microphones": [
        _TEXT,
        ("data.total_gain_db", "gain of array and noise suppression, dB"),
    ],
    "headset.radio": [
        _TEXT,
        ("data.best", "fastest setting that keeps the reserve, null when none does"),
        ("data.longest_m", "longest reach with the reserve, m"),
        ("data.received_dbm", "received power, dBm"),
    ],
    "headset.fit": [
        _TEXT,
        ("data.people.men.both", "share of men it fits, 0 to 1; also women"),
        ("data.torque_nm", "torque on the neck, N·m"),
    ],
    "headset.surroundings": [_TEXT, ("data.readings[0].state", "ok, caution or alarm")],
    "light.led": [
        _TEXT,
        ("data.leds[0].key", "best LED; use as led in the other light tools"),
        ("data.leds[0].count", "how many it takes"),
        ("data.leds[0].ma", "current of each, mA"),
        ("data.fitting", "how many LEDs of the library fit"),
    ],
    "light.driver": [
        _TEXT,
        ("data.efficiency", "0 to 1"),
        ("data.string_v", "voltage of the string, V"),
        ("data.loss_w", "heat in the driver, W"),
        ("data.flicker.state", "no effect, low risk or above low risk"),
    ],
    "light.cooling": [
        _TEXT,
        ("data.junction_c", "junction temperature, °C"),
        ("data.within_limit", "true when the junction is below its limit"),
        ("data.sink_k_per_w", "heat sink to air, K/W"),
        ("data.lumen", "light of all LEDs, lm"),
    ],
    "light.diffuser": [
        _TEXT,
        ("data.efficiency", "share of the light that comes out, 0 to 1"),
        ("data.uniformity", "darkest to brightest, 0 to 1"),
    ],
    "light.plate": [
        _TEXT,
        ("data.out", "share of the light that leaves at the top, 0 to 1"),
        ("data.uniformity", "darkest to brightest strip, 0 to 1"),
    ],
    "light.pipe": [
        _TEXT,
        ("data.through", "share of the light at the far end, 0 to 1"),
        ("data.safe_radius_mm", "inside radius from which rays along the pipe stay in"),
    ],
    "light.room": [
        _TEXT,
        ("data.mean", "mean illuminance, lx"),
        ("data.evenness", "smallest to mean, 0 to 1"),
        ("data.enough", "true when EN 12464-1 is met for the use"),
        ("data.lamps_for_need", "lamps needed for the wanted light"),
    ],
    "light.lamp": [
        _TEXT,
        ("data.lumen", "light out, lm"),
        ("data.watt", "power in, W"),
        ("data.lux", "illuminance at the distance, lx"),
        ("data.battery_hours", "running time when battery_wh is given"),
        ("data.kwh_per_year", "energy per year, kWh"),
    ],
    "protect.cushion": [
        _TEXT,
        ("data.peak_g", "greatest deceleration, g"),
        ("data.least_mm", "least thickness for the wanted limit, mm; null when there is none"),
        ("data.bottomed", "true when the pad is crushed through"),
        ("data.foams[0].key", "foam that needs the least thickness"),
    ],
    "protect.strike": [
        _TEXT,
        ("data.force_n", "greatest contact force, N"),
        ("data.deflection_mm", "movement of the middle, mm"),
        ("data.stress_mpa", "elastic bending stress, MPa"),
        ("data.bends", "true when the part yields in bending"),
    ],
    "protect.crush": [
        _TEXT,
        ("data.mean_n", "mean crush force, N"),
        ("data.crush_mm", "length used up, mm"),
        ("data.enough", "true when the tube takes all the energy"),
        ("data.per_kg_j", "energy per kilogram of tube, J/kg"),
    ],
    "protect.laminate": [
        _TEXT,
        ("data.ex", "stiffness along x, GPa"),
        ("data.ey", "stiffness along y, GPa"),
        ("data.first_factor", "times this load at the first ply failure"),
        ("data.last_factor", "times this load at the last failure"),
    ],
    "protect.wall": [
        _TEXT,
        ("data.u", "heat transfer, W/(m² K)"),
        ("data.watt", "heat flow, W"),
        ("data.faces_c", "temperatures of the faces from warm to cold, °C"),
    ],
    "protect.blanket": [
        _TEXT,
        ("data.flux", "heat flow, W/m²"),
        ("data.bare", "heat flow without foils, W/m²"),
    ],
    "protect.spacing": [
        _TEXT,
        ("data.clearance_mm", "least distance through air, mm"),
        ("data.creepage_mm", "least distance along the surface, mm"),
        ("data.sheet_kv", "short breakdown voltage of the solid sheet, kV"),
    ],
    "protect.seal": [
        _TEXT,
        ("data.squeeze", "squeeze of the cord, 0 to 1"),
        ("data.fill", "share of the groove that is full, 0 to 1"),
        ("data.good", "true when all usual limits are kept"),
        ("data.force_n", "force to press the ring in, N"),
    ],
    "protect.enclosure": [
        _TEXT,
        ("data.count", "number of screws"),
        ("data.each_n", "load of each screw, N"),
        ("data.tight", "true when the cover stays flat enough"),
        ("data.press_mm", "movement of the cover inwards under water, mm"),
    ],
    "protect.gasket": [
        _TEXT,
        ("data.need_n", "load all screws must hold, N"),
        ("data.each_n", "load of each screw, N"),
        ("data.thread", "smallest metric thread, mm; null when none is enough"),
    ],
    "testlab.tensile": [
        _TEXT,
        ("data.e_mpa", "stiffness, MPa (mean of the specimens)"),
        ("data.strength_mpa", "greatest stress, MPa"),
        ("data.break_pct", "strain at break, %"),
        ("data.tough_mj", "toughness, MJ/m³"),
        ("data.kind", "rubber, brittle, drawn, necked or ductile"),
    ],
    "testlab.rheology": [
        _TEXT,
        ("data.law", "key of the best flow law"),
        ("data.asked_pa_s", "viscosity at the asked rate, Pa·s"),
        ("data.rms", "error of the fit, share"),
    ],
    "testlab.process": [
        _TEXT,
        ("data.bar", "pressure needed, bar"),
        ("data.wall_rate", "shear rate at the wall, 1/s"),
        ("data.cool_s", "cooling time of the part, s"),
    ],
    "testlab.melt_spin": [
        _TEXT,
        ("data.d_um", "fibre diameter, µm"),
        ("data.freeze_m", "distance to the solid thread, m; null when it stays soft"),
        ("data.stress_mpa", "pull at the winder, MPa"),
    ],
    "testlab.dry_spin": [
        _TEXT,
        ("data.dry_s", "drying time, s; null when not dry"),
        ("data.dry_m", "drying distance, m"),
        ("data.end_um", "diameter in the end, µm"),
    ],
    "testlab.peel": [
        _TEXT,
        ("data.n_mm", "peel strength, N/mm"),
        ("data.g_j_m2", "energy of the bond, J/m²"),
    ],
    "testlab.lap": [
        _TEXT,
        ("data.holds_n", "load it holds in a short test, N"),
        ("data.shear_mpa", "greatest shear, MPa"),
        ("data.weak", "sheet or glue"),
    ],
    "testlab.ageing": [
        _TEXT,
        ("data.life_h", "life at the temperature of use, h"),
        ("data.ea_kj", "activation energy, kJ/mol"),
    ],
    "testlab.relax": [
        _TEXT,
        ("data.at_mpa", "stiffness after the asked time, MPa"),
        ("data.creep_pct", "creep strain after that time, %"),
    ],
    "telemetry.link": [
        _TEXT,
        ("data.load", "share of the time the line is busy (none for radio)"),
        ("data.useful", "share of the frames that come in time"),
        ("data.delay_ms.p99", "delay of 99 % of the frames, ms"),
        ("data.rate_most_hz", "most frames per second (none for radio)"),
        ("data.ok", "all checks passed"),
    ],
    "telemetry.display": [
        _TEXT,
        ("data.p95_deg", "error of the tag 95 % of the time, degrees"),
        ("data.delay_ms", "age of the picture, ms"),
    ],
    "testlab.plan": [
        _TEXT,
        ("data.total", "number of runs"),
        ("data.repeats", "repeats of each setting"),
        ("data.csv", "sheet for the results"),
    ],
    "testlab.compare": [
        _TEXT,
        ("data.groups[0].mean", "one dict for each group"),
        ("data.p", "chance of such differences without a real one; null for one group"),
    ],
    "testlab.effects": [
        _TEXT,
        ("data.rows[0].name", "largest effect first"),
        ("data.rows[0].effect", "change of the result from lowest to highest setting"),
        ("data.s", "scatter"),
    ],
    "lab.model": [
        _TEXT,
        ("data.x", "value of each name; at the end time for one with a rate"),
        ("data.names[0]", "names calculated"),
    ],
    "lab.study": [
        _TEXT,
        (
            "data.result.setting.h",
            "kind best: value of each factor <name>; found is false when "
            "no setting keeps the limits",
        ),
        (
            "data.result.outputs.d",
            "kind best: each output <name> there. Kind sweep: "
            "result.facts[i] with output, most, most_at, least, least_at, course, power; "
            "sensitivity: result.tables[i].rows; scatter: result.rows[i] with mean, sd, low, high, "
            "breaks; limits: result.rows[i] with factor, base, down, up",
        ),
        ("data.runs", "runs made"),
    ],
    "lab.compare": [
        _TEXT,
        ("data.match.rmse", "typical difference, calculated against measured"),
        (
            "data.match.verdict",
            "agrees: scatter of the test explains it; differs; pattern: follows a course "
            "or lies on one side; unknown: no repeats and no scatter given",
        ),
        ("data.fit", "none without fit; else rows[i] with name, value, range"),
    ],
    "lab.benchmarks": [
        _TEXT,
        ("data.passed", "cases within their tolerance"),
        ("data.rows[0].relative_pct", "error of each case, %; also value, reference, source"),
    ],
    "lab.fields": [_TEXT, ("data.rows[0].field", "also level: models, partly or reading")],
    "lab.investigate": [
        _TEXT,
        ("data.standing", "how far the model is checked"),
        ("data.id", "id of the investigation"),
    ],
    "project.board": [
        _TEXT,
        ("data.forecast.end", "planned end of the project"),
        ("data.forecast.p80", "day by which it is done with 80 % chance"),
        ("data.forecast.ready", "ids of the tasks that can start now"),
        ("data.projects", "id, name, tasks and done of each project"),
    ],
    "project.edit": [_TEXT, ("data.id", "id of the project"), ("data.changed", "ids changed")],
    "research.start": [_TEXT, ("data.id", "id of the research"), ("data.status", "of the run")],
    "research.answer": [
        _TEXT,
        ("data.value", "middle value of the property asked about, where sources state one"),
        ("data.unit", "its unit"),
        ("data.confidence", "high, medium or low; also data.waiting: approvals that wait"),
    ],
    "lab.records": [_TEXT, ("data.investigations", "id, title, status and stage of each")],
    "feasibility.analyze": [
        _TEXT,
        (
            "data.classification.class",
            "feasibility class the analysis finds; check op nonempty, never guess it",
        ),
    ],
    "math.solve": [
        ("result.solutions[0].x.exact", "one dict per solution, keyed by variable name"),
        ("result.solutions[0].x.numeric", "decimal value (may be null)"),
        ("result.count", "number of solutions"),
    ],
    "math.integrate": [
        ("result.value.exact", "definite or indefinite integral"),
        ("result.value.numeric", "decimal value (definite only)"),
    ],
    "math.differentiate": [("result.derivative.exact", "derivative expression")],
    "math.simplify": [("result.result.exact", "simplified expression")],
    "math.substitute": [
        ("result.result.exact", "value after substitution"),
        ("result.result.numeric", "decimal value"),
    ],
    "math.matrix": [
        ("result.eigen[0].eigenvalue.exact", "operation=eigen: one entry per eigenvalue"),
        ("result.eigen[1].eigenvalue.numeric", "decimal eigenvalue"),
    ],
    "math.limit": [("result.limit.exact", "the limit")],
    "math.series": [("result.series.exact", "the series without the order term")],
    "math.equivalent": [("result.equivalent", "true/false")],
    "science.unit_convert": [("result.value", "converted number"), ("result.unit", "unit")],
    "science.quantity": [("result.value", "number in to_unit"), ("result.unit", "unit")],
    "science.statistics": [
        ("result.descriptive.mean", "analysis=describe"),
        ("result.descriptive.std_dev", "sample standard deviation"),
        ("result.descriptive.median", ""),
        ("result.inference.mean_confidence_interval[0]", "lower bound"),
    ],
    "science.numerical": [("result.value", "method=integrate/evaluate/root: the number")],
    "science.dimensional_check": [("result.consistent", "true/false")],
    "science.evaluate_model": [("result.cases[0].values.y", "per case, keyed by definition name")],
    "science.simulate_structural": [
        ("result.displacements.n2.uy", "keyed by <node id> (not a list); metres, negative = down"),
        ("result.reactions.n1.fy", "keyed by <node id> of a support; newtons"),
        ("result.members.e1.max_abs_moment", "keyed by <element id>; N*m"),
        ("result.max.displacement.value", "largest displacement magnitude, metres"),
        ("result.analytic[0].max_abs_deflection_analytic", "built-in closed-form check, metres"),
        ("result.analytic[0].outcome", "passed/failed"),
    ],
    "science.simulate_ode": [
        ("result.final.y", "keyed by <state name>: value at the end of t_span"),
        ("result.range.y.max", "keyed by <state name>"),
    ],
    "science.simulate_thermal": [
        ("result.summary.max", "K (or degC)"),
        ("result.summary.mean", ""),
        ("result.heat_flows.left", "W/m^2 per boundary"),
        ("result.analytic.outcome", "passed/failed when a closed form exists"),
    ],
    "geometry.cad_plate": [
        ("verdict", "valid/invalid"),
        ("data.report.properties.si.mass_kg", "needs requirements.density_kg_m3"),
        ("data.report.properties.si.volume_m3", ""),
        ("data.report.properties.display.volume", "in requirements.unit^3 (e.g. mm^3)"),
    ],
    "geometry.mass_properties": [
        ("verdict", "valid/invalid"),
        ("data.properties.si.mass_kg", "needs density_kg_m3"),
        ("data.properties.display.volume", "in unit^3"),
    ],
    "earth.energy_balance": [
        ("data.effective_temperature_k", "closed form, K (about 255 for S=1361, albedo 0.3)"),
        ("data.surface_temperature_equilibrium_k", "K, includes the forcing if any"),
        ("data.warming_k", "equilibrium minus unforced, K (Planck response only)"),
        ("data.checks[1].passed", "numerical run reached the closed form (true/false)"),
    ],
    "earth.gutenberg_richter": [
        ("data.b", "Aki-Utsu maximum-likelihood b-value (about 1 for global catalogues)"),
        ("data.b_sigma", "Shi & Bolt 1-sigma uncertainty of b"),
        ("data.completeness_magnitude", "Mc used (given, or maximum curvature + 0.2)"),
        ("data.n_used", "events at or above Mc"),
        ("data.checks[0].passed", "synthetic input only: recovered the known b (true/false)"),
    ],
}

_MOTOR: dict[str, Any] = {
    "voltage_v": 24,
    "resistance_ohm": 0.3,
    "kt_nm_a": 0.03,
    "no_load_a": 0.14,
}

# One argument set per tool that produces every path above (used by the test only).
_PLATE: dict[str, Any] = {
    "name": "plate",
    "material": "al6061-t6",
    "features": [
        {"op": "box", "x": 100, "y": 60, "z": 10},
        {"op": "hole", "diameter": 10, "points": [[-35, -20], [35, -20], [-35, 20], [35, 20]]},
    ],
}

EXAMPLES: dict[str, dict[str, Any]] = {
    "math.solve": {"equations": ["x**2 - 4 = 0"]},
    "math.integrate": {"expression": "x*exp(x)", "variable": "x", "lower": "0", "upper": "1"},
    "math.differentiate": {"expression": "sin(x)*x", "variable": "x"},
    "math.simplify": {"expression": "(x**2-1)/(x-1)"},
    "math.substitute": {"expression": "x**2 - 4", "values": {"x": "2"}},
    "math.matrix": {"operation": "eigen", "a": [["4", "1"], ["2", "3"]]},
    "math.limit": {"expression": "sin(x)/x", "variable": "x", "point": "0"},
    "math.series": {"expression": "exp(x)", "variable": "x", "point": "0", "order": 4},
    "math.equivalent": {"left": "sin(x)**2+cos(x)**2", "right": "1"},
    "science.unit_convert": {"value": 72, "from_unit": "km/h", "to_unit": "m/s"},
    "science.quantity": {
        "quantities": {"m": {"value": 2, "unit": "kg"}, "a": {"value": 3, "unit": "m/s^2"}},
        "expression": "m*a",
        "to_unit": "N",
    },
    "science.statistics": {"analysis": "describe", "x": [12.1, 11.8, 12.4, 12.0, 11.9, 12.2]},
    "science.numerical": {
        "method": "integrate",
        "expression": "x**2",
        "variables": ["x"],
        "lower": 0,
        "upper": 1,
    },
    "science.dimensional_check": {
        "quantities": {
            "F": {"value": 6, "unit": "N"},
            "m": {"value": 2, "unit": "kg"},
            "a": {"value": 3, "unit": "m/s^2"},
        },
        "equation": "F = m*a",
    },
    "science.evaluate_model": {
        "definitions": [{"name": "y", "expression": "2*x"}],
        "cases": [{"id": "c1", "values": {"x": 3}}],
    },
    "science.simulate_structural": {
        "name": "cantilever",
        "nodes": [{"id": "n1", "x": 0, "y": 0}, {"id": "n2", "x": 2, "y": 0}],
        "materials": [{"id": "steel", "elastic_modulus": 2e11}],
        "sections": [{"id": "s", "area": 0.005, "second_moment": 8e-6}],
        "elements": [
            {
                "id": "e1",
                "type": "beam",
                "start": "n1",
                "end": "n2",
                "material": "steel",
                "section": "s",
            }
        ],
        "supports": [{"node": "n1", "ux": True, "uy": True, "rz": True}],
        "point_loads": [{"node": "n2", "fy": -10000}],
    },
    "science.simulate_ode": {
        "name": "decay",
        "states": [{"name": "y", "initial": 1}],
        "equations": {"y": "-y"},
        "t_span": [0, 1],
    },
    "science.simulate_thermal": {
        "name": "rod",
        "length": 1,
        "nx": 11,
        "material": {"conductivity": 50},
        "boundaries": {
            "left": {"type": "temperature", "temperature": 400},
            "right": {"type": "temperature", "temperature": 300},
        },
    },
    "geometry.cad_plate": {
        "requirements": {
            "length": 100,
            "width": 100,
            "thickness": 5,
            "hole_count": 2,
            "rows": 2,
            "hole_diameter": 10,
            "pitch": 50,
            "row_pitch": 50,
            "unit": "mm",
            "density_kg_m3": 2700,
        }
    },
    "forge.materials": {"action": "get", "material": "al6061-t6"},
    "forge.design": {"action": "library", "query": "nema17"},
    "forge.body": {"action": "shoulder_load", "height_m": 1.75, "mass_kg": 70, "payload_kg": 5},
    "forge.cad_assembly": {"template": "two_bar_linkage", "sweep_samples": 0},
    "forge.drawing": {"part": _PLATE},
    "machine.arm": {},
    "machine.studio": {},
    "forge.make": {"part": _PLATE},
    "forge.slice": {"part": _PLATE},
    "forge.mill": {"part": _PLATE},
    "forge.circuit": {"circuit": "V1 in 0 step 0 5 0.1m\nR1 in out 1k\nC1 out 0 100n"},
    "forge.board": {"circuit": "V1 in 0 5\nR1 in a 180\nD1 a 0 led_red"},
    "forge.firmware": {"run_s": 2.0},
    "forge.fea": {"analysis": "static", "template": "cantilever", "convergence": False},
    "forge.optimize": {"kind": "truss", "truss": {"benchmark": "three_bar"}},
    "forge.multibody": {"kind": "benchmark", "benchmark": {"name": "slider_crank"}},
    "flight.propeller": {"diameter_in": 10, "pitch_in": 7},
    "flight.hover": {"mass_kg": 1.5, "diameter_m": 0.25},
    "flight.turbojet": {},
    "flight.brayton": {},
    "flight.design": {"payload_kg": 100},
    "flight.simulate": {"duration_s": 3, "waypoints": [[0, 0, 0, 2]]},
    "flight.vtol": {"distance_m": 200},
    "actuator.motor": _MOTOR | {"load_nm": 0.1},
    "actuator.servo": {"motor": _MOTOR},
    "actuator.gear_pair": {
        "z1": 20,
        "z2": 60,
        "module_mm": 3,
        "face_width_mm": 30,
        "torque_nm": 200,
        "rpm": 1450,
    },
    "actuator.planetary": {"sun": 20, "planet": 20},
    "actuator.cycloidal": {
        "lobes": 10,
        "pin_circle_d_mm": 60,
        "pin_d_mm": 6,
        "eccentricity_mm": 1.5,
    },
    "actuator.harmonic": {
        "flex_teeth": 200,
        "rated_torque_nm": 67,
        "segments": [[60, 15, 2], [30, 20, 4]],
    },
    "actuator.ball_screw": {
        "diameter_mm": 20,
        "lead_mm": 5,
        "root_mm": 17,
        "dynamic_load_n": 12000,
        "force_n": 1000,
        "speed_m_s": 0.1,
        "length_mm": 600,
    },
    "actuator.lead_screw": {"major_mm": 20, "pitch_mm": 4, "force_n": 1000},
    "actuator.belt": {
        "pitch_mm": 5,
        "z1": 20,
        "z2": 40,
        "center_mm": 200,
        "torque_nm": 2,
        "rpm": 1000,
        "width_mm": 15,
        "allowable_n_per_mm": 20,
    },
    "actuator.series_elastic": {
        "stiffness_nm_rad": 300,
        "motor_inertia_kg_m2": 1e-5,
        "ratio": 50,
        "motor_torque_nm": 1,
        "motor_rpm": 5000,
    },
    "actuator.shaft": {
        "segments": [[50, 20], [100, 30], [50, 20]],
        "bearings": [10, 190],
        "loads": [[100, -2000, 0]],
        "torque_nm": 50,
    },
    "actuator.bearing": {"dynamic_load_n": 30000, "static_load_n": 16000, "radial_n": 3000},
    "actuator.element": {
        "element": {"kind": "key", "shaft_mm": 25, "torque_nm": 100, "length_mm": 30},
    },
    "robot.kinematics": {
        "robot": {"model": "puma560"},
        "target": {"xyz": [0.55, -0.15, 0.9], "rpy_deg": [0, 90, 0]},
    },
    "robot.workspace": {"robot": {"model": "six_axis"}},
    "robot.trajectory": {
        "robot": {"model": "scara"},
        "start": [0, 0, 0, 0],
        "end": [60, -45, 0.2, 90],
    },
    "robot.plan": {
        "robot": {"model": "six_axis"},
        "target": {"xyz": [0.5, 0.5, 0.3], "rpy_deg": [180, 0, 0]},
        "obstacles": [{"centre": [0.55, 0.2, 0.3], "size": [0.1, 0.1, 0.6]}],
    },
    "robot.cell": {"example": "two_arms"},
    "sensor.library": {"kind": "imu"},
    "sensor.camera": {"part": "imx219", "distance_m": 2},
    "sensor.thermal": {"part": "lepton35", "distance_m": 10, "target_m": 0.5},
    "sensor.range": {"method": "ultrasonic", "distance_m": 2, "freq_khz": 40},
    "sensor.environment": {"quantity": "humidity", "temperature_c": 25, "humidity": 60},
    "sensor.imu": {"part": "mpu6050", "seconds": 30},
    "sensor.fuse": {
        "sensors": [
            {"name": "ultrasonic", "reading_m": 2.05, "sd_m": 0.03},
            {"name": "time of flight", "reading_m": 2.01, "sd_m": 0.01},
        ]
    },
    "sensor.calibrate": {"kind": "camera", "views": 10},
    "sensor.diagnostics": {"kind": "bearing", "rpm": 1800, "fault": "outer_race"},
    "sensor.choose": {"quantity": "distance", "value": 5, "error": 0.03},
    "sensor.budget": {
        "reading": 25,
        "unit": "°C",
        "parts": [
            {"name": "accuracy", "size": 0.1},
            {"name": "noise", "size": 0.05, "shape": "sd", "averages": True},
        ],
        "samples": 10,
    },
    "sensor.filter": {"kind": "lowpass", "rate_hz": 1000, "cut_hz": 20, "signal_hz": 5},
    "sensor.coverage": {"area_m": [8, 6], "part": "ov5647", "count": 3},
    "headset.optics": {
        "kind": "birdbath",
        "focal_mm": 40,
        "lens_mm": 36,
        "display_w_mm": 15.7,
        "display_h_mm": 8.9,
        "pixels_w": 1920,
        "pixels_h": 1080,
    },
    "headset.display": {"fov_deg": 40, "pixels_per_degree": 40},
    "headset.overlay": {"object_m": 1, "image_m": 2, "latency_ms": 30},
    "headset.track": {"seconds": 20, "latency_ms": 30},
    "headset.speaker": {"fs_hz": 180, "qts": 0.7, "qes": 0.8, "vas_l": 0.05, "box_l": 0.03},
    "headset.microphones": {"layout": "endfire", "count": 4, "spacing_mm": 20, "snr_db": 0},
    "headset.radio": {"link": "ble", "distance_m": 10, "place": "office"},
    "headset.fit": {"ipd_mm": [58, 70], "mass_g": 350, "forward_mm": 60},
    "headset.surroundings": {"temperature_c": 35, "humidity": 60, "noise_dba": 92},
    "light.led": {"lumen": 1000, "cct": 4000, "cri": 80},
    "light.driver": {"kind": "buck", "led": "xpg3", "series": 4, "led_ma": 700, "supply_v": 24},
    "light.cooling": {"led": "xpg3", "count": 6, "led_ma": 700},
    "light.diffuser": {"pitch_mm": 30, "gap_mm": 20},
    "light.plate": {"length_mm": 200, "width_mm": 100, "thick_mm": 3},
    "light.pipe": {"width_mm": 3, "radius_mm": 6, "angle_deg": 90},
    "light.room": {"length_m": 6, "width_m": 4, "lamps_x": 3, "lamps_y": 2, "lamp_lumen": 3000},
    "light.lamp": {"led": "xpg3", "count": 6, "led_ma": 700, "battery_wh": 50},
    "protect.cushion": {"foam": "epp60", "mass_kg": 5, "drop_m": 1, "thick_mm": 30, "limit_g": 100},
    "protect.strike": {"material": "steel", "thick_mm": 8, "ball_mm": 10, "drop_m": 0.05},
    "protect.crush": {"material": "steel", "size_mm": 50, "wall_mm": 1.5, "mass_kg": 60},
    "protect.laminate": {"ply": "t300", "angles": [0, 45, -45, 90, 90, -45, 45, 0], "nx": 100},
    "protect.wall": {"layers": [["gypsum", 12.5], ["mineral_wool", 100]], "hot_c": 20, "cold_c": 0},
    "protect.blanket": {"hot_c": 20, "cold_c": -196, "shields": 10},
    "protect.spacing": {"working_v": 230, "category": 2, "degree": 2, "material": "fr4"},
    "protect.seal": {"kind": "piston", "bore_mm": 50, "cord_mm": 3.53, "bar": 10},
    "protect.enclosure": {"solid": "6", "water": "7", "length_mm": 160, "width_mm": 100},
    "protect.gasket": {},
    "testlab.tensile": {},
    "testlab.rheology": {},
    "testlab.process": {},
    "testlab.melt_spin": {},
    "testlab.dry_spin": {},
    "testlab.peel": {},
    "testlab.lap": {},
    "testlab.ageing": {},
    "testlab.relax": {},
    "telemetry.link": {"channels": 6, "seconds": 5},
    "telemetry.display": {"seconds": 5},
    "testlab.plan": {},
    "testlab.compare": {},
    "testlab.effects": {},
    "lab.model": {"model": "k=0.5\ndx/dt=-k*x\nx(0)=10", "end": 4},
    "lab.study": {
        "kind": "best",
        "model": "h=0.05\nd=1/h^3\nm=4*h",
        "factors": [{"name": "h", "low": 0.02, "high": 0.1}],
        "outputs": [{"name": "m"}, {"name": "d", "most": 5000}],
    },
    "lab.compare": {},
    "lab.benchmarks": {"field": "telecommunications"},
    "lab.fields": {},
    "lab.investigate": {
        "question": "How long does a 1 m pendulum swing?",
        "model": "L=1\nT=2*pi*sqrt(L/9.81)",
    },
    "lab.records": {},
    "project.edit": {
        "action": "create",
        "name": "Pump test",
        "lines": "Choose the sensor | 1-2-3\nBuild the rig | 5 | #1",
    },
    "project.board": {},
    "research.start": {"question": "What is the yield strength of annealed copper?"},
    "research.answer": {},
    "feasibility.analyze": {"concept": "personal flight pack"},
    "geometry.mass_properties": {
        "solid": {"kind": "box", "size": [10, 20, 30]},
        "unit": "mm",
        "density_kg_m3": 7850,
    },
    "earth.energy_balance": {"co2_ratio": 2.0},
    "earth.gutenberg_richter": {"synthetic": {"b": 1.0, "n": 2000, "mc": 3.0, "seed": 0}},
}


def shape_text(tool_id: str) -> str:
    """One line for the catalogue, or "" when there is no hint for the tool."""
    items = RESULT_SHAPES.get(tool_id)
    if not items:
        return ""
    return "; ".join(f"{p}{f' ({n})' if n else ''}" for p, n in items)
