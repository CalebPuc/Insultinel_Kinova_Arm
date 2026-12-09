The lab operator explicitly triggers one reviewed joint-space out-and-back gesture. The app does not take motion commands from vision or move the gripper. The Omen and Pi package are unchanged. The existing park monitor can disarm when the real arm moves; PARK again once the arm has returned and the operator has rechecked the grip.

The lab lead must review the full interpolated path with the mounted payload and keep people outside the physical arm workspace. Two nearby joint positions do not by themselves prove Cartesian direction or clearance. Supply the two approved positions, in radians and joint_1 through joint_6 order, in gesture.json. Set reviewed_with_payload true only after the actual path has been reviewed. The supplied poses are unreviewed. Review the complete out-and-back path and the three-second travel time per leg with the face mounted before enabling it.

With the single physical Kinova driver running, copy this folder into its ROS container (use the actual name from docker ps):

    docker cp ./Insultinel_Lab_Gesture insultinel-integrated:/tmp/
    docker exec -it insultinel-integrated bash
    source /opt/ros/jazzy/setup.bash
    cd /tmp/Insultinel_Lab_Gesture
    python3 lab_gesture.py gesture.json

This last command only checks the file. Once the operator has cleared the area, run with --execute and type GESTURE in that terminal:

    python3 lab_gesture.py gesture.json --execute

Do not run it concurrently with another motion client or use browser motion controls during execution. The program checks the physical driver and fresh joint feedback at the approved starting pose. It requests cancellation if feedback is lost; cancellation is not a physical emergency stop. Use the lab's normal stop procedure if needed. This software has not been tested on the physical arm.
