"""The exercises that Headwind knows: one list for the workout builder (services/workout_builder.py), the form of a workout, and later the log
for strength (TODO.md). A step of a workout has the id of its exercise as `exercise` (training_plan._clean_step finds it from the name), thus
never change an id. A new name needs no other change.

A pattern is a kind of movement, and its body weight exercises are a ladder: `rung` 1 is for a beginner, and MAX_RUNG is very difficult. With
a weight, the athlete selects how heavy it is, so `rung` is only the first rung from which the exercise makes sense."""
from collections import namedtuple

EQUIPMENT = {'bar': 'Pull-up bar', 'dips': 'Dip bars or parallettes', 'rings': 'Rings or a suspension trainer', 'bands': 'Resistance bands',
             'dumbbells': 'Dumbbells', 'kettlebell': 'Kettlebell', 'barbell': 'Barbell and rack', 'bench': 'Weight bench', 'machines': 'Gym machines'}
WEIGHTS = ('dumbbells', 'kettlebell', 'barbell', 'machines')
PROTECT = {'knees': 'Knees', 'shoulders': 'Shoulders', 'back': 'Lower back', 'wrists': 'Wrists'}
MAX_RUNG = 6

# id, name, pattern, muscles, needs (all of the words, each a choice with |), rung, amount (repetitions, or seconds for a hold), options, how
Exercise = namedtuple('Exercise', 'id name pattern muscles needs rung low high hold each_side weighted strains how')


def _e(id, name, pattern, muscles, rung, amount, how, needs='', hold=False, each_side=False, strains=''):
    return Exercise(id, name, pattern, muscles, tuple(needs.split()), rung, amount[0], amount[1], hold, each_side,
                    any(o in WEIGHTS for w in needs.split() for o in w.split('|')), tuple(strains.split()), how)


_ALL = (
    # Push, away from the chest
    _e('wall_press_up', 'Wall press-up', 'push', 'Chest, triceps', 1, (10, 15), 'Put your hands on a wall at the height of your shoulders. Lower your chest to the wall, then push back. Keep your body straight.'),
    _e('incline_press_up', 'Incline press-up', 'push', 'Chest, triceps', 2, (8, 12), 'Put your hands on a stable table or worktop. Lower your chest to the edge, then push back. A lower surface is more difficult.', strains='wrists'),
    _e('knee_press_up', 'Knee press-up', 'push', 'Chest, triceps', 2, (8, 12), 'Start on your hands and knees, with your body straight from the knees to the head. Lower your chest to the floor, then push up.', strains='wrists'),
    _e('press_up', 'Press-up', 'push', 'Chest, triceps, core', 3, (8, 15), 'Put your hands below your shoulders and keep your body in one straight line. Lower your chest to the floor, then push up.', strains='wrists'),
    _e('diamond_press_up', 'Diamond press-up', 'push', 'Triceps, chest', 4, (6, 12), 'Do a press-up with your hands together below your chest. Keep your elbows near your body.', strains='wrists shoulders'),
    _e('decline_press_up', 'Decline press-up', 'push', 'Upper chest, shoulders', 4, (8, 15), 'Put your feet on a stable chair and your hands on the floor. Do a press-up with your body straight.', strains='wrists shoulders'),
    _e('ring_press_up', 'Ring press-up', 'push', 'Chest, triceps, core', 4, (6, 12), 'Hold the rings near the floor. Do a press-up and keep the rings still. Turn the rings out at the top.', needs='rings', strains='shoulders'),
    _e('archer_press_up', 'Archer press-up', 'push', 'Chest, triceps', 5, (4, 8), 'Put your hands wide apart. Lower your body to one hand and keep the other arm straight. Push back to the middle.', each_side=True, strains='wrists shoulders'),
    _e('one_arm_press_up', 'One-arm press-up', 'push', 'Chest, triceps, core', 6, (3, 6), 'Put your feet wide apart and one hand below your chest. Lower your body slowly, then push up. Keep your hips level.', each_side=True, strains='wrists shoulders'),
    _e('band_press', 'Band chest press', 'push', 'Chest, triceps', 1, (10, 15), 'Put the band behind your upper back and hold one end in each hand. Push your hands forward until your arms are straight.', needs='bands'),
    _e('floor_press', 'Dumbbell floor press', 'push', 'Chest, triceps', 1, (8, 12), 'Lie on your back with a dumbbell in each hand. Push the dumbbells up, then lower them until your upper arms touch the floor.', needs='dumbbells'),
    _e('dumbbell_bench_press', 'Dumbbell bench press', 'push', 'Chest, triceps', 2, (6, 12), 'Lie on the bench with a dumbbell in each hand. Lower them to the sides of your chest, then push them up.', needs='dumbbells bench', strains='shoulders'),
    _e('bench_press', 'Barbell bench press', 'push', 'Chest, triceps', 3, (5, 10), 'Lie on the bench. Lower the bar to the middle of your chest, then push it up. Use the safety bars of the rack.', needs='barbell bench', strains='shoulders'),
    _e('machine_chest_press', 'Machine chest press', 'push', 'Chest, triceps', 1, (8, 12), 'Adjust the seat so that the handles are at the height of your chest. Push the handles forward, then let them come back slowly.', needs='machines'),

    # Press, up from the shoulders, and dips
    _e('wall_slide', 'Wall slide', 'press', 'Shoulders, upper back', 1, (8, 12), 'Stand with your back and arms against a wall. Move your arms up the wall and down again. Keep your ribs down.'),
    _e('elevated_pike', 'Pike press-up on a table', 'press', 'Shoulders, triceps', 2, (6, 10), 'Put your hands on a stable table and push your hips up and back. Bend your elbows to bring your head near the table, then push back.', strains='wrists shoulders'),
    _e('chair_dip', 'Chair dip', 'press', 'Triceps, chest', 3, (6, 12), 'Put your hands on the edge of a stable chair and your feet in front of you. Bend your elbows to lower your body, then push up.', strains='wrists shoulders'),
    _e('pike_press_up', 'Pike press-up', 'press', 'Shoulders, triceps', 3, (6, 12), 'Put your hands and feet on the floor and your hips high. Lower the top of your head to the floor between your hands, then push up.', strains='wrists shoulders'),
    _e('feet_up_pike', 'Pike press-up with raised feet', 'press', 'Shoulders, triceps', 4, (5, 10), 'Put your feet on a stable chair and your hips above your shoulders. Lower your head near the floor, then push up.', strains='wrists shoulders'),
    _e('bar_dip', 'Dip', 'press', 'Triceps, chest, shoulders', 4, (5, 12), 'Hold your body up between the bars with straight arms. Bend your elbows to approximately 90 degrees, then push up.', needs='dips|rings', strains='shoulders'),
    _e('wall_handstand_lower', 'Slow wall handstand press-up', 'press', 'Shoulders, triceps', 5, (3, 6), 'Go into a handstand with your feet on a wall. Lower your head to a cushion in 4 seconds. Come down and start again.', strains='wrists shoulders'),
    _e('wall_handstand_press_up', 'Wall handstand press-up', 'press', 'Shoulders, triceps', 6, (3, 8), 'Go into a handstand with your feet on a wall. Lower your head to the floor with control, then push up.', strains='wrists shoulders'),
    _e('band_overhead_press', 'Band overhead press', 'press', 'Shoulders, triceps', 1, (10, 15), 'Stand on the band and hold the ends at your shoulders. Push your hands up until your arms are straight.', needs='bands', strains='shoulders'),
    _e('dumbbell_press', 'Dumbbell overhead press', 'press', 'Shoulders, triceps', 1, (6, 12), 'Hold the dumbbells at your shoulders. Push them up until your arms are straight. Keep your ribs down.', needs='dumbbells', strains='shoulders'),
    _e('kettlebell_press', 'Kettlebell overhead press', 'press', 'Shoulders, core', 2, (5, 10), 'Hold the kettlebell at your shoulder. Push it up until your arm is straight. Do not lean to the side.', needs='kettlebell', each_side=True, strains='shoulders'),
    _e('barbell_press', 'Barbell overhead press', 'press', 'Shoulders, triceps', 3, (5, 8), 'Hold the bar at your shoulders. Push it up until your arms are straight. Do not lean back.', needs='barbell', strains='shoulders back'),

    # Row, to the chest
    _e('band_row', 'Band row', 'row', 'Upper back, biceps', 1, (10, 15), 'Sit with straight legs and put the band around your feet. Pull your hands to your waist, then let them go forward slowly.', needs='bands'),
    _e('high_inverted_row', 'Inclined row', 'row', 'Upper back, biceps', 2, (8, 12), 'Hold the rings or bars and lean back with straight arms. Pull your chest to your hands. If you stand more upright, it is easier.', needs='rings|dips'),
    _e('inverted_row', 'Inverted row', 'row', 'Upper back, biceps, core', 3, (6, 12), 'Hang below the rings or bars with your heels on the floor and your body straight. Pull your chest up to your hands.', needs='rings|dips'),
    _e('raised_inverted_row', 'Inverted row with raised feet', 'row', 'Upper back, biceps, core', 4, (6, 12), 'Do an inverted row with your heels on a stable chair. Keep your body straight.', needs='rings|dips'),
    _e('archer_row', 'Archer row', 'row', 'Upper back, biceps', 5, (4, 8), 'Do an inverted row to one hand, and keep the other arm straight.', needs='rings|dips', each_side=True, strains='shoulders'),
    _e('tuck_front_lever_row', 'Tuck front lever row', 'row', 'Upper back, core', 6, (3, 6), 'Hang with your knees at your chest and your back level. Pull your hips up to the bar and keep your back level.', needs='bar|rings', strains='shoulders'),
    _e('dumbbell_row', 'Dumbbell row', 'row', 'Upper back, biceps', 1, (8, 12), 'Put one hand on a stable chair and keep your back flat. Pull the dumbbell to your waist, then lower it slowly.', needs='dumbbells', each_side=True),
    _e('kettlebell_row', 'Kettlebell row', 'row', 'Upper back, biceps', 1, (8, 12), 'Put one hand on a stable chair and keep your back flat. Pull the kettlebell to your waist, then lower it slowly.', needs='kettlebell', each_side=True),
    _e('barbell_row', 'Barbell row', 'row', 'Upper back, biceps', 3, (6, 10), 'Bend at the hips and keep your back flat. Pull the bar to your waist, then lower it slowly.', needs='barbell', strains='back'),
    _e('cable_row', 'Seated cable row', 'row', 'Upper back, biceps', 1, (8, 12), 'Sit upright with your knees a little bent. Pull the handle to your waist, then let it go forward slowly.', needs='machines'),

    # Pull, down from above
    _e('scapular_pull', 'Shoulder blade pull-up', 'pull', 'Upper back, grip', 1, (6, 10), 'Hang from the bar with straight arms. Pull your shoulders down without a bend in your elbows, then relax.', needs='bar|rings', strains='shoulders'),
    _e('slow_pull_up_lower', 'Slow pull-up lower', 'pull', 'Back, biceps', 2, (3, 5), 'Step up so that your chin is above the bar. Lower your body in 5 seconds until your arms are straight.', needs='bar|rings', strains='shoulders'),
    _e('band_pull_up', 'Band-assisted pull-up', 'pull', 'Back, biceps', 2, (5, 10), 'Hang the band from the bar and put one foot or knee in it. Pull your chin above the bar, then lower slowly.', needs='bar bands', strains='shoulders'),
    _e('chin_up', 'Chin-up', 'pull', 'Back, biceps', 3, (3, 8), 'Hold the bar with your palms to your face. Pull your chin above the bar, then lower until your arms are straight.', needs='bar|rings', strains='shoulders'),
    _e('pull_up', 'Pull-up', 'pull', 'Back, biceps', 4, (4, 10), 'Hold the bar with your palms away from you. Pull your chin above the bar, then lower until your arms are straight.', needs='bar|rings', strains='shoulders'),
    _e('l_pull_up', 'L-sit pull-up', 'pull', 'Back, biceps, core', 5, (3, 6), 'Hold your legs straight in front of you, and do pull-ups in this position.', needs='bar|rings', strains='shoulders'),
    _e('archer_pull_up', 'Archer pull-up', 'pull', 'Back, biceps', 6, (2, 5), 'Hold the bar wide. Pull your body to one hand and keep the other arm almost straight.', needs='bar|rings', each_side=True, strains='shoulders'),
    _e('band_pulldown', 'Band pulldown', 'pull', 'Back, biceps', 1, (10, 15), 'Attach the band above you. Kneel and pull your hands down to your shoulders, then let them go up slowly.', needs='bands'),
    _e('lat_pulldown', 'Lat pulldown', 'pull', 'Back, biceps', 1, (8, 12), 'Hold the bar wider than your shoulders. Pull it to the top of your chest, then let it go up slowly.', needs='machines', strains='shoulders'),

    # Back, for a day of pulls with nothing to pull on
    _e('prone_y', 'Prone Y raise', 'back', 'Upper back, shoulders', 1, (8, 12), 'Lie on your front with your arms in a Y above your head. Lift your arms with your thumbs up, then lower them slowly.'),
    _e('reverse_snow_angel', 'Reverse snow angel', 'back', 'Upper back, shoulders', 2, (8, 12), 'Lie on your front with your hands off the floor. Move your straight arms from above your head to your hips, and back.', strains='shoulders'),
    _e('floor_pull', 'Floor pull', 'back', 'Back, shoulders', 3, (6, 12), 'Lie on your front on a smooth floor, with a towel below your body. Reach forward and pull your body to your hands.'),
    _e('elbow_lift', 'Reverse plank on elbows', 'back', 'Upper back', 2, (8, 12), 'Lie on your back with your elbows at your sides. Push your elbows into the floor to lift your upper back, then lower slowly.'),
    _e('swimmer', 'Swimmer', 'back', 'Lower and upper back', 2, (10, 16), 'Lie on your front with your arms forward. Lift the opposite arm and leg, then change sides. Count each lift.', strains='back'),

    # Squat, two legs
    _e('chair_squat', 'Chair squat', 'squat', 'Thighs, glutes', 1, (8, 15), 'Stand in front of a chair. Sit down slowly, touch the chair, then stand up. Keep your heels on the floor.'),
    _e('squat', 'Squat', 'squat', 'Thighs, glutes', 2, (10, 20), 'Put your feet as wide as your shoulders. Lower your hips as far as you can with your heels on the floor, then stand up.', strains='knees'),
    _e('tempo_squat', 'Slow squat', 'squat', 'Thighs, glutes', 3, (8, 15), 'Do a squat. Take 4 seconds to go down, wait 1 second at the bottom, then stand up.', strains='knees'),
    _e('jump_squat', 'Jump squat', 'squat', 'Thighs, glutes, calves', 4, (6, 12), 'Do a squat and jump up. Land softly with bent knees.', strains='knees back'),
    _e('cossack_squat', 'Cossack squat', 'squat', 'Thighs, inner thighs, hips', 4, (5, 10), 'Put your feet wide apart. Lower your body to one side and keep the other leg straight.', each_side=True, strains='knees'),
    _e('shrimp_squat', 'Shrimp squat', 'squat', 'Thighs, glutes', 5, (4, 8), 'Stand on one leg and hold the other foot behind you. Lower the back knee to the floor, then stand up.', each_side=True, strains='knees'),
    _e('pistol_squat', 'Pistol squat', 'squat', 'Thighs, glutes, balance', 6, (3, 8), 'Stand on one leg with the other leg in front. Lower your hips as far as you can, then stand up.', each_side=True, strains='knees'),
    _e('goblet_squat', 'Goblet squat', 'squat', 'Thighs, glutes, core', 1, (8, 12), 'Hold one weight at your chest. Do a squat and keep your chest up.', needs='dumbbells|kettlebell', strains='knees'),
    _e('back_squat', 'Barbell squat', 'squat', 'Thighs, glutes, back', 3, (5, 8), 'Put the bar on your upper back. Do a squat and keep your back flat. Use the safety bars of the rack.', needs='barbell', strains='knees back'),
    _e('leg_press', 'Leg press', 'squat', 'Thighs, glutes', 1, (8, 12), 'Put your feet in the middle of the plate. Bend your knees to approximately 90 degrees, then push. Keep your lower back on the seat.', needs='machines', strains='knees'),

    # Hinge, from the hips
    _e('glute_bridge', 'Glute bridge', 'hinge', 'Glutes, hamstrings', 1, (10, 15), 'Lie on your back with bent knees. Push your hips up until your body is straight, wait 1 second, then lower.'),
    _e('hip_thrust_chair', 'Hip thrust', 'hinge', 'Glutes, hamstrings', 2, (10, 15), 'Put your upper back on a stable sofa or bench. Push your hips up until they are level, then lower.'),
    _e('single_leg_bridge', 'Single-leg bridge', 'hinge', 'Glutes, hamstrings', 3, (8, 12), 'Do a glute bridge with one foot on the floor and the other leg straight.', each_side=True),
    _e('hamstring_walkout', 'Hamstring walkout', 'hinge', 'Hamstrings, glutes', 3, (5, 10), 'Hold a glute bridge. Walk your heels away in small steps, then walk back. Keep your hips up.'),
    _e('single_leg_deadlift', 'Single-leg deadlift', 'hinge', 'Hamstrings, glutes, balance', 4, (8, 12), 'Stand on one leg. Bend at the hip and move the other leg back until your body is level, then stand up.', each_side=True),
    _e('towel_leg_curl', 'Sliding leg curl', 'hinge', 'Hamstrings, glutes', 5, (5, 10), 'Lie on your back with your heels on a towel on a smooth floor. Lift your hips, slide your heels away, then pull them back.'),
    _e('nordic_lower', 'Nordic curl lower', 'hinge', 'Hamstrings', 6, (3, 6), 'Kneel with your heels held down by a partner or a heavy sofa. Lower your body forward as slowly as you can.', strains='knees'),
    _e('band_good_morning', 'Band good morning', 'hinge', 'Hamstrings, back', 1, (10, 15), 'Stand on the band and put it behind your neck. Bend at the hips with a flat back, then stand up.', needs='bands', strains='back'),
    _e('dumbbell_rdl', 'Dumbbell Romanian deadlift', 'hinge', 'Hamstrings, glutes, back', 1, (8, 12), 'Hold the dumbbells in front of your legs. Push your hips back with a flat back until you feel your hamstrings, then stand up.', needs='dumbbells', strains='back'),
    _e('kettlebell_deadlift', 'Kettlebell deadlift', 'hinge', 'Glutes, hamstrings, back', 1, (8, 12), 'Put the kettlebell between your feet. Push your hips back, hold it with a flat back, then stand up.', needs='kettlebell', strains='back'),
    _e('kettlebell_swing', 'Kettlebell swing', 'hinge', 'Glutes, hamstrings, back', 3, (10, 20), 'Swing the kettlebell between your legs. Push your hips forward quickly to bring it to the height of your chest.', needs='kettlebell', strains='back'),
    _e('deadlift', 'Barbell deadlift', 'hinge', 'Glutes, hamstrings, back', 3, (4, 6), 'Stand with the bar above the middle of your feet. Hold it with a flat back, then push the floor away and stand up.', needs='barbell', strains='back'),
    _e('leg_curl', 'Machine leg curl', 'hinge', 'Hamstrings', 1, (8, 12), 'Adjust the pad to your lower leg. Bend your knees, then let the weight go back slowly.', needs='machines'),

    # One leg at a time
    _e('low_step_up', 'Step-up on a low step', 'single', 'Thighs, glutes', 1, (8, 12), 'Put one foot on a stair. Push through that foot to stand up, then lower slowly.', each_side=True),
    _e('reverse_lunge', 'Reverse lunge', 'single', 'Thighs, glutes', 2, (8, 12), 'Step back and lower the back knee near the floor. Push through the front foot to stand up.', each_side=True, strains='knees'),
    _e('split_squat', 'Split squat', 'single', 'Thighs, glutes', 3, (8, 12), 'Put one foot far in front of the other. Lower the back knee to the floor, then push up. Do not move your feet.', each_side=True, strains='knees'),
    _e('rear_foot_split_squat', 'Bulgarian split squat', 'single', 'Thighs, glutes', 4, (6, 12), 'Put your back foot on a stable chair. Lower your hips straight down, then push through the front foot.', each_side=True, strains='knees'),
    _e('jump_lunge', 'Jump lunge', 'single', 'Thighs, glutes, calves', 5, (6, 10), 'Go down into a lunge, jump, and change legs in the air. Land softly.', each_side=True, strains='knees back'),
    _e('single_leg_box_squat', 'Single-leg squat to a chair', 'single', 'Thighs, glutes, balance', 5, (5, 8), 'Stand on one leg in front of a chair. Sit down slowly, then stand up on the same leg.', each_side=True, strains='knees'),
    _e('dumbbell_lunge', 'Dumbbell lunge', 'single', 'Thighs, glutes', 2, (8, 12), 'Hold a dumbbell in each hand. Step back into a lunge, then push through the front foot to stand up.', needs='dumbbells', each_side=True, strains='knees'),
    _e('dumbbell_step_up', 'Dumbbell step-up', 'single', 'Thighs, glutes', 2, (8, 12), 'Hold a dumbbell in each hand. Step up on a stable step or bench, then lower slowly.', needs='dumbbells', each_side=True, strains='knees'),

    # Calves and feet
    _e('calf_raise', 'Calf raise', 'calf', 'Calves', 1, (12, 20), 'Stand near a wall. Lift your heels as high as you can, wait 1 second, then lower slowly.'),
    _e('single_calf_raise', 'Single-leg calf raise', 'calf', 'Calves', 2, (8, 15), 'Stand on one foot on the edge of a step. Lift your heel high, then lower it below the step.', each_side=True),
    _e('bent_calf_raise', 'Bent-knee calf raise', 'calf', 'Lower calves', 3, (10, 15), 'Stand on one foot with the knee bent. Lift your heel high, then lower it slowly.', each_side=True),
    _e('dumbbell_calf_raise', 'Dumbbell calf raise', 'calf', 'Calves', 2, (10, 15), 'Hold a dumbbell and stand on one foot on the edge of a step. Lift your heel high, then lower it below the step.', needs='dumbbells', each_side=True),

    # Core
    _e('dead_bug', 'Dead bug', 'core', 'Abdominals', 1, (6, 10), 'Lie on your back with your arms and knees up. Lower one arm and the opposite leg, then change. Keep your lower back on the floor.', each_side=True),
    _e('bird_dog', 'Bird dog', 'core', 'Core, back, glutes', 1, (6, 10), 'Start on your hands and knees. Reach one arm forward and the opposite leg back, wait 2 seconds, then change.', each_side=True),
    _e('knee_plank', 'Plank on your knees', 'core', 'Abdominals', 1, (20, 30), 'Hold your body straight on your elbows and knees. Breathe normally.', hold=True),
    _e('plank', 'Plank', 'core', 'Abdominals, shoulders', 2, (30, 45), 'Hold your body straight on your elbows and toes. Do not let your hips go down.', hold=True),
    _e('side_plank', 'Side plank', 'core', 'Side abdominals, hips', 3, (40, 60), 'Hold your body straight on one elbow and the side of your foot. Keep your hips up.', hold=True, each_side=True, strains='shoulders'),
    _e('hollow_hold', 'Hollow hold', 'core', 'Abdominals', 3, (20, 40), 'Lie on your back with your lower back on the floor. Lift your shoulders and straight legs, and hold. Bend your knees to make it easier.', hold=True),
    _e('hanging_knee_raise', 'Hanging knee raise', 'core', 'Abdominals, grip', 3, (6, 12), 'Hang from the bar. Lift your knees to your chest without a swing, then lower slowly.', needs='bar|rings', strains='shoulders'),
    _e('v_up', 'V-up', 'core', 'Abdominals', 4, (6, 12), 'Lie on your back. Lift your straight legs and arms at the same time and touch your feet, then lower slowly.', strains='back'),
    _e('l_sit', 'L-sit', 'core', 'Abdominals, triceps', 5, (10, 20), 'Hold your body up with straight arms and your legs straight in front of you. Bend one knee to make it easier.', needs='dips|rings', hold=True, strains='wrists'),
    _e('long_plank', 'Long-lever plank', 'core', 'Abdominals, shoulders', 5, (20, 40), 'Hold a plank with your elbows in front of your head. Do not let your hips go down.', hold=True, strains='shoulders back'),
    _e('hanging_leg_raise', 'Hanging leg raise', 'core', 'Abdominals, grip', 5, (5, 10), 'Hang from the bar. Lift your straight legs to the height of your hips or higher, then lower slowly.', needs='bar|rings', strains='shoulders'),
    _e('dragon_flag_lower', 'Dragon flag lower', 'core', 'Abdominals', 6, (3, 6), 'Lie on a bench and hold it behind your head. Lift your straight body, then lower it slowly.', needs='bench', strains='back shoulders'),
    _e('band_antirotation', 'Band anti-rotation press', 'core', 'Side abdominals', 1, (8, 12), 'Attach the band at the height of your chest and stand side-on. Push your hands forward and do not let the band turn you.', needs='bands', each_side=True),
    _e('suitcase_carry', 'Suitcase carry', 'core', 'Side abdominals, grip', 1, (40, 60), 'Hold one heavy weight at your side and walk. Do not lean.', needs='dumbbells|kettlebell', hold=True, each_side=True),

    # Arms
    _e('band_curl', 'Band curl', 'arms', 'Biceps', 1, (10, 15), 'Stand on the band. Bend your elbows to bring your hands to your shoulders, then lower slowly.', needs='bands'),
    _e('dumbbell_curl', 'Dumbbell curl', 'arms', 'Biceps', 1, (8, 12), 'Hold a dumbbell in each hand. Bend your elbows, then lower slowly. Do not swing.', needs='dumbbells'),
    _e('dumbbell_triceps', 'Dumbbell triceps extension', 'arms', 'Triceps', 1, (8, 12), 'Hold one dumbbell above your head with your two hands. Bend your elbows to lower it behind your head, then push up.', needs='dumbbells', strains='shoulders'),
    _e('ring_curl', 'Ring curl', 'arms', 'Biceps', 3, (6, 12), 'Lean back and hold the rings with straight arms. Bend your elbows to bring your hands to your forehead.', needs='rings'),

    # Quick movements, for the heart and lungs
    _e('march', 'High-knee march', 'cardio', 'Heart and lungs, hips', 1, (30, 45), 'March on the spot. Lift your knees to the height of your hips and move your arms.', hold=True),
    _e('shadow_boxing', 'Shadow boxing', 'cardio', 'Heart and lungs, shoulders', 1, (30, 45), 'Punch the air with alternate hands and move on your feet.', hold=True),
    _e('step_jack', 'Step jack', 'cardio', 'Heart and lungs', 2, (30, 45), 'Step to one side and lift your arms above your head, then change sides. Continue quickly.', hold=True),
    _e('mountain_climber', 'Mountain climber', 'cardio', 'Heart and lungs, core', 3, (30, 45), 'Start at the top of a press-up. Bring one knee to your chest, then change legs quickly.', hold=True, strains='wrists'),
    _e('jumping_jack', 'Jumping jack', 'cardio', 'Heart and lungs, calves', 3, (30, 60), 'Jump your feet apart and lift your arms above your head, then jump back.', hold=True, strains='knees'),
    _e('burpee', 'Burpee', 'cardio', 'Heart and lungs, full body', 4, (30, 45), 'Put your hands on the floor, jump your feet back, jump them forward, then jump up.', hold=True, strains='knees wrists back'),
    _e('high_knees', 'High knees', 'cardio', 'Heart and lungs, hips', 4, (30, 60), 'Run on the spot and lift your knees to the height of your hips.', hold=True, strains='knees'),
    _e('burpee_press_up', 'Burpee with a press-up', 'cardio', 'Heart and lungs, full body', 6, (30, 45), 'Do a burpee and add a press-up when your feet are back.', hold=True, strains='knees wrists back shoulders'),

    # Movements for a warm-up
    _e('arm_circles', 'Arm circles', 'warm', 'Shoulders', 1, (30, 40), 'Make large circles with your arms, first forward and then back.', hold=True),
    _e('hip_circles', 'Hip circles', 'warm', 'Hips', 1, (30, 40), 'Stand with your hands on your hips. Make large circles, and change direction halfway.', hold=True),
    _e('leg_swings', 'Leg swings', 'warm', 'Hips, hamstrings', 1, (40, 60), 'Hold a wall. Swing one leg forward and back in a relaxed way.', hold=True, each_side=True),
    _e('cat_cow', 'Cat and cow', 'warm', 'Back', 1, (30, 45), 'Start on your hands and knees. Slowly round your back, then let it go down and look up.', hold=True),
    _e('inchworm', 'Inchworm', 'warm', 'Hamstrings, shoulders, core', 2, (30, 45), 'Bend down and walk your hands forward to a plank. Walk your feet to your hands and stand up.', hold=True, strains='wrists'),
    _e('light_march', 'March on the spot', 'warm', 'Full body', 1, (40, 60), 'March with relaxed arms until you feel warm.', hold=True),

    # Stretches and mobility. rung is not used
    _e('hip_flexor_stretch', 'Hip flexor stretch', 'stretch', 'Front of the hips', 1, (60, 90), 'Kneel on one knee and put the other foot in front. Move your hips forward until you feel the front of the hip. Use a cushion.', hold=True, each_side=True),
    _e('hamstring_stretch', 'Hamstring stretch', 'stretch', 'Back of the thighs', 1, (60, 90), 'Lie on your back and lift one straight leg. Hold it behind the thigh and pull it to you.', hold=True, each_side=True),
    _e('calf_stretch', 'Calf stretch', 'stretch', 'Calves', 1, (60, 80), 'Put your hands on a wall and one foot back. Keep the back heel down and the knee straight.', hold=True, each_side=True),
    _e('figure_four', 'Figure four stretch', 'stretch', 'Glutes, hips', 1, (60, 90), 'Lie on your back and put one ankle on the other knee. Pull the lower leg to your chest.', hold=True, each_side=True),
    _e('quad_stretch', 'Thigh stretch', 'stretch', 'Front of the thighs', 1, (60, 80), 'Lie on your side and pull your top foot to your hips. Keep your knees together.', hold=True, each_side=True),
    _e('butterfly', 'Butterfly stretch', 'stretch', 'Inner thighs', 1, (45, 75), 'Sit with the soles of your feet together. Let your knees go down and lean forward a little.', hold=True),
    _e('deep_squat_hold', 'Deep squat hold', 'stretch', 'Hips, ankles', 1, (30, 60), 'Hold the bottom of a squat with your heels down. Hold a door frame if necessary.', hold=True, strains='knees'),
    _e('childs_pose', 'Child’s pose', 'stretch', 'Back, shoulders', 1, (45, 60), 'Kneel, sit back on your heels and reach your arms forward on the floor. Breathe slowly.', hold=True),
    _e('doorway_stretch', 'Doorway chest stretch', 'stretch', 'Chest, shoulders', 1, (45, 60), 'Put your forearms on the two sides of a door frame. Step forward until you feel your chest.', hold=True),
    _e('thread_needle', 'Thread the needle', 'stretch', 'Upper back', 1, (60, 80), 'Start on your hands and knees. Move one arm below your chest and put that shoulder on the floor.', hold=True, each_side=True),
    _e('cobra', 'Cobra stretch', 'stretch', 'Abdominals, spine', 1, (30, 45), 'Lie on your front and push your chest up with your hands. Keep your hips on the floor.', hold=True, strains='back wrists'),
    _e('spinal_twist', 'Lying twist', 'stretch', 'Back, hips', 1, (60, 80), 'Lie on your back and let your bent knees fall to one side. Keep your shoulders on the floor.', hold=True, each_side=True),
    _e('downward_dog', 'Downward dog', 'stretch', 'Hamstrings, calves, shoulders', 1, (40, 60), 'Put your hands and feet on the floor and push your hips up and back. Bend your knees if necessary.', hold=True, strains='wrists'),
    _e('worlds_greatest', 'Lunge with rotation', 'stretch', 'Hips, upper back', 1, (60, 90), 'Take a long step forward and put your hands on the floor. Turn your chest and lift one arm, then lower it.', hold=True, each_side=True, strains='wrists'),
    _e('triceps_stretch', 'Triceps and lat stretch', 'stretch', 'Triceps, side of the back', 1, (45, 60), 'Lift one arm, bend the elbow and pull it gently with your other hand.', hold=True, each_side=True),
)
BY_ID = {e.id: e for e in _ALL}
_BY_NAME = {e.name.lower(): e for e in _ALL}
NAMES = sorted(e.name for e in _ALL)
EACH_SIDE, HALFWAY = ', each side', ', change sides halfway'


def find(name):
    """The exercise with this name, as a person or the AI writes it, or None."""
    text = ' '.join(str(name or '').lower().split()).replace("'", '’')
    for suffix in (EACH_SIDE, HALFWAY):
        text = text.removesuffix(suffix)
    return _BY_NAME.get(text)


def step_name(e):
    """What a step calls it. A hold for the two sides is one time, thus the clock of the apps does not stop in the middle."""
    return e.name + ((HALFWAY if e.hold else EACH_SIDE) if e.each_side else '')


def possible(e, equipment, protect=(), avoid=()):
    """Whether the athlete has what it needs, and wants to do it."""
    return all(any(o in equipment for o in w.split('|')) for w in e.needs) and not set(e.strains) & set(protect) and e.id not in avoid


def of(pattern, equipment, protect=(), avoid=()):
    return [e for e in _ALL if e.pattern == pattern and possible(e, equipment, protect, avoid)]


def guide(steps):
    """The exercises in the steps of a workout, each one time, in their sequence."""
    seen = {}
    for s in steps:
        for x in s.get('steps', [s]):
            if x.get('exercise') in BY_ID:
                seen.setdefault(x['exercise'], BY_ID[x['exercise']])
    return list(seen.values())
