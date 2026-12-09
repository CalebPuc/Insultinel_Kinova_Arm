# Load what the Insultinel controller needs. In every container terminal:
#     source /root/workspaces/Insultinel_Integration/insultinel_env.sh
# (or the path where this folder is). Uses the ROS inside the course image.
if [ -z "$ROS_DISTRO" ] && [ -f /opt/ros/jazzy/setup.bash ]; then
    source /opt/ros/jazzy/setup.bash
fi
# Only if pymoveit2 lives in a separate workspace, uncomment and edit:
# source /root/workspaces/YOUR_WORKSPACE/install/setup.bash
export ROS_DOMAIN_ID=${ROS_DOMAIN_ID:-0}      # keep the container's value, else 0
cd "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
if python3 -c "import rclpy, pymoveit2" 2>/dev/null; then
    echo "Insultinel env ready: ROS ${ROS_DISTRO:-?}, domain $ROS_DOMAIN_ID, in $(pwd)"
else
    echo "WARNING: rclpy or pymoveit2 not importable; source the workspace that provides them"
fi
