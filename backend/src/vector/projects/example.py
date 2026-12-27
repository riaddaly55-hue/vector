"""The one example: a generic test stand for a small electric motor. Made only when asked for."""

NAME = "Example: motor test stand"
GOAL = ("Measure speed, torque, current and temperature of small electric motors up to 200 W, "
        "with a report for each motor.")  # fmt: skip
#: title | days | needs | part | milestone
TASKS = """
Write down what must be measured, and how exactly | 1-2-3 | | Design | Design settled
Collect published test methods for small motors | 1-2-4 | #1 | Design | Design settled
Choose the brake and its power | 1-1-2 | #1, #2 | Design | Design settled
Choose the torque sensor | 1-1-3 | #1, #3 | Design | Design settled
Choose speed, current and temperature sensors | 1-1-2 | #1 | Design | Design settled
Draw the frame and the motor mounts | 2-3-6 | #3, #4 | Mechanics | Design settled
Check shaft, coupling and guard | 1-1-2 | #6 | Mechanics | Design settled
Check the frame for stiffness and resonance | 1-2-3 | #6 | Mechanics | Design settled
Circuit for supply, brake and emergency stop | 2-3-5 | #3, #5 | Electronics | Design settled
Failure analysis of the stand | 1-1-2 | #7, #9 | Design | Design settled
Order material and bought parts | 5-10-20 | #4, #5, #10, #8 | Mechanics | Stand built
Make the frame parts | 2-4-7 | #11 | Mechanics | Stand built
Make the coupling and the guard | 1-2-3 | #11 | Mechanics | Stand built
Assemble the frame and line up the shafts | 1-2-4 | #12, #13 | Mechanics | Stand built
Lay out and order the circuit board | 3-5-9 | #9 | Electronics | Stand built
Solder and test the board | 1-2-4 | #15 | Electronics | Stand built
Wire the stand and the emergency stop | 1-2-3 | #14, #16 | Electronics | Stand built
Firmware: read the sensors | 2-3-5 | #5 | Software | Stand built
Firmware: hold a load torque | 2-4-8 | #18, #3 | Software | Stand built
Live view and recording | 2-3-5 | #18 | Software | Stand built
Test the emergency stop and the limits | 1-1-2 | #17, #19 | Tests | First motor measured
Calibrate torque with weights | 1-1-2 | #17, #18 | Tests | First motor measured
Calibrate speed, current and temperature | 1-1-2 | #17, #18 | Tests | First motor measured
Measure the first motor at five loads | 1-2-3 | #20, #21, #22, #23 | Tests | First motor measured
Compare with the data sheet and the motor model | 1-1-2 | #24 | Tests | First motor measured
Uncertainty of every value | 1-2-3 | #24 | Tests | First motor measured
Write the report template | 1-1-2 | #25, #26 | Tests | First motor measured
Write the instructions for safe use | 1-1-2 | #21 | Tests | First motor measured
"""
DECISIONS = [
    ("Hysteresis brake instead of a second motor as load", "holds torque at standstill and has no "
     "ripple; 200 W of heat are easy to carry away", "second motor feeding power back"),
    ("Supply limited to 48 V", "no dangerous touch voltage, and all motors up to 200 W run on it",
     "mains rectifier"),
]  # fmt: skip
