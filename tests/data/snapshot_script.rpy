define m = Character("Mila", color="#26d55c")
define y = Character(_("Yuki"), who_color="#ffaa00")
define mc = Character("[player]")
define narr = Character(None)
define e = Character("Everybody")
define ghost = Character("{i}The Ghost{/i}", color="#aaaaaa")

label start:
    scene bg room with dissolve
    play music "audio/theme.ogg"
    "You wake up. [player] is already late."
    m happy "Good morning! You're up early, for once."
    mc "Five more minutes."
    y "Don't even think about it..."
    e "Happy birthday!"
    menu:
        "Get up":
            m "That's the spirit."
        "Stay in bed":
            y "I'll get the cold water."
    python:
        secret = "not dialogue"
    $ renpy.pause(1.0)
    ghost "Boo.\" She said \"boo\"."
    m "A line with {i}tags{/i} and {w=0.5}pauses{/w}."
    "[player] \"quotes\" and escaped \ backslash."
    jump ending

label ending:
    narr "The end."
    m "Bye!" with fade
