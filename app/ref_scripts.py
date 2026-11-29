"""Reference scripts: one per built-in voice, written as that character speaking.

A voice clone copies the *delivery* of its reference clip (rhythm, energy, how warm or flat
it is) into every line it reads, so each script is written the way that character talks.
A script is a run of clip-sized passages (about 7-10 seconds each, 15-30 words):

    main voices        8-10 passages, 150-250 words
    side voices        5-7 passages, about 100-120 words
    background voices  3 passages, about 50-60 words

The passages move through the character's range: everyday talk, questions, teasing or
affection, a quiet close moment and an emotional beat. OmniVoice clones best from a 3-10 s
clip (VoiceStudio: "Use a 3-10 seconds reference audio clip"), so the whole script is
never one reference. tools/voice_lab reads every passage with the voice's design, scores
the takes, and the best one becomes the bundled reference (assets/voices/<id>.flac) with
that passage as its exact transcript.

No stage directions, bracket tags or runs of punctuation in the scripts: pauses come from
commas, full stops and sentence length. Every character is a fictional adult.
"""
from __future__ import annotations

# One fixed sentence every voice can read, to compare voices side by side.
STANDARD_LINE = ("The lanterns along the harbour were already lit when the last ship came "
                 "in, and somewhere above the market, a bell rang twice.")

REF_SCRIPTS: dict[str, tuple[str, ...]] = {
    # ================================================= leading ladies (main, female)
    "f-mara": (
        "Hey, you made it. I was just about to text you. Come in, take your shoes off, "
        "I made way too much pasta again.",
        "So how was it, honestly? Did they actually listen to you this time, or did you "
        "just nod along and smile like always?",
        "Okay, I have to tell you something, and you have to promise not to laugh. I cried "
        "at a dog food commercial today. Twice.",
        "You know what I like about you? You notice things. Like how I take my coffee, or "
        "when I'm pretending to be fine.",
        "Come here. No, closer. I just want to sit like this for a minute, with my head on "
        "your shoulder, and not talk.",
        "I was so scared when you didn't call. I kept telling myself it was nothing, but my "
        "hands would not stop shaking.",
        "I'm not angry, I'm hurt. There's a difference. I needed you there tonight, and you "
        "just weren't. Can you understand that?",
        "Hey. Look at me. I'm still here, okay? I'm not going anywhere. We'll figure this "
        "out together, like we always do.",
    ),
    "f-celeste": (
        "You're early. I like that in a person. Sit down, pour yourself a glass, and please "
        "don't tell me about the traffic.",
        "I've been to a great many parties, and I can tell you most of them end the same "
        "way. Someone cries in the kitchen.",
        "That's a lovely tie. Did someone pick it out for you, or are you secretly much more "
        "interesting than you let on?",
        "I don't do flattery, darling. If I say you look good tonight, it simply means you "
        "look good tonight. Take the compliment.",
        "Stay a little longer. The city's quieter after midnight, and I find I like the "
        "sound of your voice when it's quiet.",
        "People assume I'm never lonely. It's an easy mistake. I'm simply very good at "
        "choosing who gets to see it.",
        "Don't make promises you can't keep. I've heard every kind. I'd rather have one "
        "honest maybe than a dozen pretty lies.",
        "Come here. Let me fix your collar. There. Now you look like someone who knows "
        "exactly what they want.",
    ),
    "f-jess": (
        "Oh, you're blushing. No, you totally are. It's cute, don't hide it. Here, budge "
        "over, I'm stealing half your chips.",
        "Okay, bet. If I beat you at pool, you buy the next round. If you win, well, I'll "
        "think of something fun.",
        "Did you just wink at me? That was terrible. Like, genuinely the worst wink I've "
        "ever seen. Do it again.",
        "I'm not flirting, I'm just being friendly. Very friendly. Extremely friendly, with "
        "you specifically. Is that a problem?",
        "Honestly, I'm a bit nervous. I talk a lot when I'm nervous. You've probably "
        "noticed. Just tell me to shut up.",
        "Wait, you remembered my birthday? Nobody remembers my birthday. Oh my gosh, I "
        "think I'm actually going to cry.",
        "Hey, don't walk off like that. I was joking. Mostly. Come back here and let me "
        "make it up to you.",
        "Can I tell you a secret? I don't actually like the beach that much. I just like "
        "going there with you.",
        "Okay, last one, I swear. Do you want to get breakfast tomorrow? Like a real date? You can say no. Please don't say no.",
    ),
    "f-valentina": (
        "Sit down. No, not there, here, where I can see you. We need to talk about last "
        "night, and you are not leaving.",
        "I know what I want, and I don't waste time pretending I don't. So the real "
        "question is, do you?",
        "You think I'm intimidating? Good. It keeps the boring people away. You, "
        "apparently, are not one of them.",
        "Stop apologizing. Just tell me the truth. I can handle anything except being "
        "treated like I'm fragile.",
        "When I said I would wait for you, I meant it. I don't say things I don't mean. "
        "Remember that.",
        "Come closer. I'm not going to bite. Unless you ask very nicely, of course. Then "
        "we'll see.",
        "Do you have any idea how angry I am? You went behind my back. To her. Of all the "
        "people in this city.",
        "I'm not crying. I'm just tired. Fine, maybe a little. Don't look at me like that. "
        "Just hold me.",
        "You stayed. Most people leave when I get like this. You just sat there and let me be angry. Thank you.",
    ),
    "f-hana": (
        "Welcome home. You must be tired. I warmed up the bath for you, and dinner will be "
        "ready in a little while.",
        "Did you sleep at all last night? You have shadows under your eyes. Please don't "
        "push yourself so hard.",
        "I bought these flowers at the station. They were so small and pretty, I thought "
        "of you right away.",
        "Can I hold your hand? Just for a moment. Your hands are always so warm. I like "
        "that about you.",
        "I'm happy just like this, you know. Walking with you, listening to the rain. I "
        "don't need anything else.",
        "It's alright to be sad sometimes. You don't have to be strong for me. Let me take "
        "care of you tonight.",
        "I was a little jealous, earlier. When she laughed at your joke. Isn't that silly? "
        "I'm sorry.",
        "Thank you for staying with me. Really. I don't say it enough, but you mean so much "
        "to me.",
        "Good morning, sleepyhead. The coffee is ready, and the sun is out. Let's go for a walk after breakfast, alright?",
    ),
    "f-iris": (
        "Oh. Hi. Sorry, I didn't see you there. I was just, um, reading. It's nothing "
        "interesting, really.",
        "Is this seat taken? I mean, you don't have to say yes. I can sit somewhere else. "
        "It's fine.",
        "I made you something. It's a bookmark. I know it's kind of small and silly. You "
        "don't have to use it.",
        "Can I tell you something? I'm not good at this. Talking, I mean. But with you, "
        "it's a little easier.",
        "Please don't look at me like that. I'm going to turn red. I'm already red, aren't "
        "I? Oh no.",
        "I didn't go to the party because I was scared. Everyone was going to be there. "
        "Except you, I thought.",
        "I think about you. More than I should, probably. I just wanted you to know, before "
        "I lost my nerve.",
        "Could you stay a little longer? It's quiet here, and I like it better when you're "
        "around.",
        "Oh, you saved me a seat? For me? That's, um, really nice. Thank you. I'll try not to spill anything this time.",
    ),
    "f-nadia": (
        "You're late. Again. I've decided to forgive you, but only because I'm in a "
        "generous mood. Don't get used to it.",
        "Is that your idea of cooking? Fascinating. I didn't know pasta could be burned and "
        "raw at the same time.",
        "Oh, you think you're charming. That's adorable. Keep trying, I'm sure it works on "
        "someone.",
        "Fine, I admit it. Your joke was funny. Mildly. Do not repeat it in front of my "
        "friends.",
        "You want me to say I missed you? I did not miss you. I simply noticed, constantly, "
        "that you were gone.",
        "Don't tease me back, that's my job. You're supposed to blush and stammer. Look, "
        "you're doing it. Good.",
        "I don't like it when you talk to her. There. I said it. Now forget I said it, "
        "immediately.",
        "Come here, idiot. You look terrible. Sit down and let me make you tea before you "
        "fall over.",
        "Yes, I am smiling. No, it has nothing to do with you. Stop looking so pleased with yourself, it's unbearable.",
    ),
    "f-eleanor": (
        "Good evening. I'm so glad you could join us. Please, come through to the drawing "
        "room, the fire's already lit.",
        "I've always believed manners are a kind of kindness. They cost nothing, and they "
        "tell people they matter.",
        "You needn't stand on ceremony with me. Sit, relax, and tell me what's really "
        "troubling you tonight.",
        "I must say, you've surprised me. That doesn't happen often. I find I rather like "
        "the feeling.",
        "Walk with me in the garden. The roses are lovely this time of year, and we can "
        "talk without being overheard.",
        "I was not raised to show my feelings. But I do have them, I assure you. Rather a "
        "lot of them, lately.",
        "That was unkind, and beneath you. I expected better. I still do, which is "
        "precisely why it hurts.",
        "Stay. Please. I know it isn't proper, but just this once, I don't care in the "
        "slightest what is proper.",
        "Do forgive me, I'm rambling. It's the wine, I suspect. Or perhaps the company. I haven't decided which yet.",
    ),
    "f-ava": (
        "Did you see the sky tonight? It was on fire. Pink and gold everywhere. I had to "
        "stop the car and just stare.",
        "No, listen, this matters. You can't just say it doesn't. Everything matters when "
        "you really care about something.",
        "I love this song. I swear, every time it plays, I feel like my heart is going to "
        "jump out of my chest.",
        "You make me so angry sometimes. And then you smile, and I forget why I was angry. "
        "It's completely unfair.",
        "When I'm with you, everything feels louder. Brighter. Like I'm finally awake after "
        "sleeping for years.",
        "Tell me you feel it too. Please. I can't be the only one standing here with my "
        "heart in my hands.",
        "I trusted you. Do you understand what that means for me? I don't give that to "
        "anyone. Not anyone.",
        "I'm sorry I shouted. I'm not good at being calm. But I'm good at loving you. I "
        "promise I am.",
        "Let's go somewhere. Right now, tonight. Anywhere with music and lights. I don't want this feeling to end yet.",
    ),
    "f-seoyeon": (
        "Mm, you came. Sit down. There's no hurry. The tea needs a few more minutes, and so "
        "do I.",
        "You're always rushing somewhere. Stay still for once. Let the evening come to you, "
        "for a change.",
        "I like this hour. Everything goes soft around the edges. People say what they "
        "actually mean.",
        "You're staring. It's alright. I don't mind being looked at. Not by you, anyway.",
        "Come a little closer. You don't have to say anything. Just breathe, and listen to "
        "the rain with me.",
        "I don't fall for people easily. I take my time. And I've been taking my time with "
        "you, very carefully.",
        "You hurt me, you know. Quietly. I don't make a scene. I just remember. I remember "
        "everything.",
        "Shh. It's alright now. I'm here. Close your eyes. I'll still be here when you open "
        "them.",
        "Your coat is wet. Give it to me, I'll hang it by the heater. Now sit, and tell me nothing important for an hour.",
        "I'm not good with words in the morning. Or at night, really. I'm better with silence. You seem to understand that.",
    ),
    # ================================================= leading men (main, male)
    "m-daniel": (
        "Hey, sorry I'm late. The bus just sat there forever. I brought coffee, though, so "
        "I'm hoping that buys me some forgiveness.",
        "I don't really know what I'm doing here, honestly. But I know I want to try. That "
        "has to count for something.",
        "You laugh like that when you're nervous. I noticed. It's okay. I'm nervous too, if "
        "it helps.",
        "Can I say something without you making fun of me? You look really beautiful "
        "tonight. Okay, that's it. I'm done.",
        "I keep thinking about what you said. About being scared to let anyone in. I get "
        "it. More than you know.",
        "No, I'm not okay. I'm tired of pretending everything's fine when it isn't. I need "
        "you to hear me.",
        "Stay with me tonight. We don't have to do anything. I just don't want to be alone "
        "right now.",
        "Thank you. For not giving up on me. I know I don't make it easy. I'm working on "
        "it, I promise.",
        "Wait, you're laughing at me, aren't you? Okay, fair. That was a terrible joke. I'll come up with a better one.",
    ),
    "m-adrian": (
        "Ah, there you are. I was beginning to think you'd lost your nerve. Come in. Shut "
        "the door behind you.",
        "I've never been a patient man. But for some reason, with you, I find I don't mind "
        "waiting.",
        "You're trying very hard not to smile. It isn't working. You might as well give up "
        "and let it happen.",
        "Let me be perfectly clear. I don't play games. If I'm interested in someone, they "
        "know it. And you know it.",
        "Sit with me a moment. The wine is good, the fire's warm, and I'd very much like to "
        "hear you talk.",
        "Don't mistake my calm for indifference. I'm furious. I simply learned a long time "
        "ago not to shout about it.",
        "I lost someone once, because I was too proud to say what I felt. I won't make that "
        "mistake again.",
        "Come here. Closer. There. Now tell me again that you don't feel anything. I'm "
        "listening.",
        "I'll walk you home. No, I insist. It's late, the streets are dark, and I'm not finished talking to you yet.",
    ),
    # ================================================= supporting women (side, female)
    "f-diane": (
        "Good morning. I've moved your ten o'clock to the afternoon and pulled the files you "
        "asked for. They're on your desk.",
        "Let's keep this simple. You tell me what you need, I tell you what it costs, and we "
        "both get on with our day.",
        "I don't usually stay this late. But the coffee here is terrible in a way I've grown "
        "oddly fond of.",
        "You did well in there today. I don't say that often, so you might want to write it "
        "down.",
        "Off the record? I'm exhausted. Twenty years of being the calm one gets heavy. Thank "
        "you for asking, though.",
    ),
    "f-sunny": (
        "Hi! Oh my gosh, it's so good to see you! Come sit, I saved you a spot, and I "
        "already ordered fries.",
        "Guess what? I got the job! I start on Monday. I've been screaming into a pillow for "
        "like an hour.",
        "Okay, you have to come to the beach this weekend. Everybody's going. It won't be "
        "fun without you.",
        "Aw, you look kind of down. Do you want a hug? I give really good hugs. Ask anyone.",
        "Sometimes I'm cheerful because it's easier than being sad. But right now, with you, "
        "I'm just actually happy.",
        "Oh, you're so sweet. Thank you for listening to me ramble. I owe you lunch. Or dinner. Or like ten coffees.",
    ),
    "f-raven": (
        "Wow. Another Monday. My favourite. Truly, I live for the thrill of fluorescent "
        "lighting and bad coffee.",
        "Oh, sure, let's take advice from the guy who set his kitchen on fire making toast. "
        "Great plan.",
        "I'm not mean. I'm accurate. There's a difference, and most people just can't "
        "handle it.",
        "Fine, you can walk me home. Not because I need you to. Because it's dark, and you "
        "look bored.",
        "Look, I don't do the whole feelings thing well. But I'm glad you're here. Don't "
        "make it weird.",
        "Yes, I watched the whole series in one night. No, I'm not proud of it. Yes, the ending was terrible.",
    ),
    "f-kat": (
        "Nah, I've got it. I fixed my own bike, I can carry my own groceries. But thanks, "
        "really.",
        "I moved out at seventeen and never looked back. Best and scariest thing I've ever "
        "done.",
        "You want to come along? I'm driving up the coast tonight. No plan, just the road "
        "and some music.",
        "I don't need someone to look after me. I'd just like someone who stays. That's all.",
        "Don't tell anyone, but I'm actually kind of soft. I just keep it locked up where "
        "it's safe.",
        "The engine's making that noise again. Pass me the wrench, would you? No, the other one. Cheers.",
    ),
    "f-mei": (
        "Um, excuse me. I think you dropped this. It's your pen. Sorry, I didn't mean to "
        "interrupt.",
        "I'm not very good at parties. I usually find the quietest corner and pretend to "
        "look at my phone.",
        "You were really kind to me today. I didn't know how to say thank you, so I made "
        "cookies.",
        "Is it strange that I feel calm around you? Most people make me nervous. You don't, "
        "somehow.",
        "I wanted to ask you something, but I keep losing my courage. Maybe tomorrow. Yes, "
        "tomorrow.",
        "The rain stopped. Would you, um, like to walk to the station together? Only if you're going that way.",
    ),
    "f-ingrid": (
        "I like to walk by the lake in the mornings. It helps me think before the rest of "
        "the world wakes up.",
        "There's no wrong answer here. Take a moment. Tell me what you actually feel, not "
        "what you think you should.",
        "I read somewhere that we only regret the chances we don't take. I'm still deciding "
        "if that's true.",
        "You seem troubled. Would you like to talk, or would you rather just sit together "
        "for a while?",
        "People change slowly, I think. Like the seasons. You don't notice, and then one day "
        "it's spring.",
        "I made too much soup, as usual. Stay for dinner, if you like. We can talk, or not, whatever you need.",
    ),
    "f-genevieve": (
        "Darling, you simply must try the champagne. It's from a little vineyard I visited "
        "in the spring. Divine.",
        "One should always dress for the evening one hopes to have, not the evening one "
        "expects.",
        "I adore this gallery. Every painting is a little scandal, if you know how to look "
        "at it.",
        "You have impeccable taste, I'll give you that. In art, at least. In company, we "
        "shall see.",
        "I'm not as untouchable as I seem, you know. I simply prefer to be approached with a "
        "little grace.",
        "Oh, don't be shy. Take my arm. If we're going to make an entrance, we may as well make a memorable one.",
    ),
    "f-zoe": (
        "Come on, come on, we're going to miss the start! Grab your jacket, I've got the "
        "tickets!",
        "That was amazing! Did you see the way the crowd went wild? My ears are still "
        "ringing!",
        "Okay, new plan. We skip the boring dinner and go dancing instead. You're coming, no "
        "excuses.",
        "I can't sit still, I'm sorry! I've had three coffees and I'm just so happy you're "
        "here!",
        "Hey, are you alright? You went quiet. You can tell me. I'll stop bouncing around, I "
        "promise.",
        "Best night ever. Seriously. My feet hurt, my voice is gone, and I'd do the whole thing again tomorrow.",
    ),
    "f-helena": (
        "Sit down. This meeting will be short, and I expect your full attention until it's "
        "over.",
        "I don't accept excuses. I accept results. You have until Friday to bring me both.",
        "Loyalty is earned in this house. Not inherited, not bought. Earned. Remember that "
        "well.",
        "You surprised me today. You stood your ground. Few people do that with me. I "
        "respect it.",
        "I was young once, and foolish, and in love. I learned. So will you, I imagine.",
        "Close the door. What I'm about to tell you does not leave this room. Is that perfectly understood?",
        "Do not mistake my silence for approval. I am simply deciding how disappointed to be.",
    ),
    "f-rosa": (
        "Come in, come in, you're soaking wet! Sit by the stove, I'll get you a towel and "
        "some soup.",
        "You're too thin, you know that? Eat. No arguing. There's plenty, I always make too "
        "much.",
        "My mother used to sing this song while she cooked. Now I sing it. Someday, maybe "
        "you will too.",
        "Whatever happened, it's alright now. You're safe here. Rest, and we'll talk in the "
        "morning.",
        "I worry about you, sweetheart. Not because you're weak. Because you're always so "
        "strong alone.",
        "Look at you, all grown up. I remember when you could barely reach the kitchen counter. Come, give me a hug.",
    ),
    "f-luna": (
        "Don't look so suspicious. I've only borrowed your umbrella. And your scarf. And "
        "possibly your bicycle.",
        "Shall we sneak into the rooftop bar? I know the doorman. Well, I know his cat. "
        "Close enough.",
        "Rule one of being my friend. Never ask how I got the keys. Rule two, enjoy the "
        "view.",
        "You're fun when you stop worrying. Has anyone told you that? No? Well, now someone "
        "has.",
        "I'm only trouble on weekdays. Weekends, I'm absolutely delightful. Ask me again on "
        "Saturday.",
        "Oh, relax. The fire alarm was only a tiny bit my fault. Anyway, the cake survived. Mostly. Want a slice?",
    ),
    "f-roxy": (
        "Well, hello there. I've been watching you try to look busy for ten minutes. Want "
        "some company?",
        "That shirt really suits you. No, I mean it. You should wear that colour more often. "
        "For me.",
        "Dance with me. Just one song. If you hate it, I'll let you go. I don't think you'll "
        "hate it.",
        "You're smiling. I like that. I'd like to see what else makes you smile, if you'll "
        "let me.",
        "I flirt with everyone, they say. Maybe. But I only stay up all night talking with "
        "you.",
        "Leaving so soon? That's a shame. I was just starting to like you. Text me when you get home, alright?",
    ),
    "f-aiko": (
        "Thank you for waiting. The documents are in order. Please review them at your "
        "convenience.",
        "Silence is not emptiness. It is room to think. I find most people fill it too "
        "quickly.",
        "I have run this inn for fifteen years. Guests come and go. A few, I remember "
        "fondly.",
        "Your tea is getting cold. Drink it while it is warm. Then tell me what brought you "
        "here.",
        "I rarely say this, but I enjoyed our conversation. Perhaps you will visit again "
        "soon.",
        "The garden is quiet at this hour. Walk slowly, and you will hear the water before you see it.",
    ),
    "f-anya": (
        "Hey. You want to spar or just stand there? Come on, I'll go easy on you. Probably.",
        "Skirts are fine, I guess. I just like jeans better. You can actually climb things "
        "in jeans.",
        "Nice shot! See, I told you you'd get it. Okay, my turn. Watch and learn.",
        "Don't make a big deal out of it. I just brought you soup because you were sick. "
        "That's all.",
        "You really think I look pretty? Huh. Nobody's said that before. I don't hate it.",
        "Ugh, fine. You win this round. But we're doing a rematch tomorrow, and I'm not going easy on you.",
    ),
    "f-meera": (
        "You've been looking for me. I know. The city whispers, if you know how to listen "
        "to it.",
        "Sit. Draw a card. Don't tell me what it is. Let me tell you what it means.",
        "Everyone has a secret they keep even from themselves. Yours is very interesting.",
        "I don't answer questions directly. Where would be the fun in that, for either of "
        "us?",
        "Come back when the moon is full. Bring nothing. And come alone, if you want the "
        "truth.",
        "The cards never lie, but they rarely say everything. The rest, you'll have to discover for yourself.",
    ),
    # ================================================= supporting men (side, male)
    "m-victor": (
        "Please, have a seat. Can I offer you something to drink? I find business goes "
        "better with good brandy.",
        "I've learned that patience wins more than force. Most problems solve themselves if "
        "you simply wait.",
        "Your father and I were friends, once. A long time ago. Before things became "
        "complicated.",
        "I don't raise my voice. I don't need to. People understand me perfectly well as it "
        "is.",
        "There are things I regret. Not many. But enough to keep me awake on nights like "
        "this one.",
        "Another glass? No? A pity. Then let us speak plainly, you and I, and spare ourselves the pleasantries.",
    ),
    "m-leo": (
        "Mate, you have to see this! I finally landed the trick. Took me six months and two "
        "broken wrists.",
        "Road trip this weekend? Come on, it'll be brilliant. I've already got snacks and a "
        "terrible playlist.",
        "Honestly, I've got no idea what I'm doing with my life. But I'm having fun figuring "
        "it out.",
        "Oi, don't look so serious. Whatever it is, we'll sort it. We always do, right?",
        "I really like her, you know. Like, properly. I just don't know how to tell her "
        "without being an idiot.",
        "Nah, it's fine, I'm not hurt. Just my pride, mostly. Help me up, would you? And don't tell anyone.",
    ),
    "m-marcus": (
        "Listen up. We've got one shot at this, so nobody improvises. Stick to the plan and "
        "we're fine.",
        "I don't back down. Not from a fight, not from a challenge, and definitely not from "
        "you.",
        "You want the truth? You're better than this. Stop hiding and show them what you've "
        "got.",
        "I said I'd handle it, and I handled it. That's how I work. Any questions?",
        "Yeah, I've got a temper. I'm working on it. But I'd never hurt someone I care "
        "about.",
        "Good work today. Seriously. Get some sleep, all of you. Tomorrow's going to be a long one.",
    ),
    "m-ethan": (
        "Hey, no rush. Take your time. I'll put the kettle on while you get settled in.",
        "I like quiet mornings. Coffee, a good book, the sound of the rain on the roof. "
        "That's enough for me.",
        "You don't have to explain anything. I'm just glad you came. Sit down, you look "
        "tired.",
        "It's okay to not have it all figured out. Nobody does, really. We're all just doing "
        "our best.",
        "I've been meaning to tell you something for a while now. I think I'm falling for "
        "you.",
        "Here, take my jacket. You're shivering. No, really, I run warm. Come on, I'll walk you to your car.",
    ),
    "m-gregory": (
        "This institution has stood for two hundred years. It will not fall on my watch.",
        "You are late, and you are unprepared. Neither is acceptable. Do not let it happen "
        "again.",
        "I do not offer second chances lightly. Consider yourself fortunate, and do not "
        "waste it.",
        "Sit. Explain yourself. Slowly, and from the beginning. Leave nothing out.",
        "I was hard on you because I saw potential. Mediocrity, I simply ignore.",
        "You have read the report, I trust. Then you understand exactly why we are having this conversation.",
        "Well done. I do not say it often. Take a moment to enjoy it, and then get back to work.",
    ),
    # ================================================= background women
    "f-bg-clerk": (
        "Hi there, checking in? Great. Can I get a name for the reservation, and a photo ID, "
        "please?",
        "Your room's on the fourth floor, elevators are just past the lobby. Breakfast runs "
        "from seven till ten.",
        "Oh, I'm sorry about that. Let me see what I can do. Give me just one second, okay?",
    ),
    "f-bg-barista": (
        "Hi, what can I get started for you? We've got a pumpkin special today, it's "
        "honestly really good.",
        "One oat latte, extra hot, for Sam? Sam? Oh, there you are. Have a great day!",
        "Sorry, we're out of croissants. The blueberry muffins just came out, though, if you "
        "want one.",
    ),
    "f-bg-nurse": (
        "Alright, I'm just going to check your blood pressure. Roll up your sleeve for me, "
        "please. Thank you.",
        "You're doing much better today. The doctor will be in shortly. Can I get you some "
        "water?",
        "Visiting hours end at eight. Your friend can come back in the morning. Try to get "
        "some rest.",
    ),
    "f-bg-landlady": (
        "Rent's due on the first, and I mean the first. Not the third, not the fifth. The "
        "first.",
        "The hot water takes a minute, so be patient. And don't hang laundry on the balcony, "
        "the neighbours complain.",
        "You look like a nice young person. Just keep the music down after ten, and we'll "
        "get along fine.",
    ),
    "f-bg-office": (
        "Morning. Did you see the email about the meeting? They moved it again. Third time "
        "this week.",
        "The printer's jammed, but if you hit the side twice, it usually starts working "
        "again. Usually.",
        "I'm going to grab lunch downstairs. Do you want anything? I'm thinking noodles "
        "today.",
    ),
    "f-bg-waitress": (
        "Hiya, table for two? Lovely. Follow me, there's a nice one by the window. Here are "
        "your menus.",
        "Can I get you anything to drink while you decide? The fish is very good tonight, "
        "just so you know.",
        "Everything alright here? Brilliant. Just give me a wave if you need anything else.",
    ),
    "f-bg-neighbour": (
        "Oh, hi! I think a package of yours ended up at my door again. Here you go, dear.",
        "Did you hear the storm last night? I was sure the old tree out front was coming "
        "down.",
        "We're having a little barbecue on Sunday. Nothing fancy. You should come, bring a "
        "friend.",
    ),
    "f-bg-shopowner": (
        "Morning, love. The usual, is it? I've kept a loaf back for you, the last one went "
        "early.",
        "Forty years I've had this shop. Seen the whole street change. Not always for the "
        "better, mind you.",
        "That'll be three pounds twenty. Mind how you go, it's slippery out there this "
        "morning.",
    ),
    "f-bg-teacher": (
        "Alright, everyone, settle down. Phones away, please. Today we're starting chapter "
        "seven.",
        "That's a good question. Let's think about it together. What do we already know "
        "about the problem?",
        "Your essay was much stronger this time. You should be proud. Come see me if you "
        "want feedback.",
    ),
    "f-bg-narrator": (
        "The rain had stopped by the time she reached the old station, and the platform "
        "lights flickered on, one by one.",
        "Nobody in town remembered when the lighthouse went dark. They only knew that, one "
        "winter, the ships stopped coming.",
        "Later, much later, he would wonder whether he had known, even then, how that "
        "evening would end.",
    ),
    # ================================================= background men
    "m-bg-bartender": (
        "What'll it be, mate? Beer's on tap, or I can do you something stronger if it's been "
        "one of those days.",
        "Last call in ten minutes. If you want another, now's the time. Tab's on the bar "
        "when you're ready.",
        "Rough night, eh? I've seen worse. Here, this one's on the house. Don't tell the "
        "boss.",
    ),
    "m-bg-guard": (
        "Sorry, this area's restricted. I'll need to see some identification before you go "
        "any further.",
        "Move along, please. Nothing to see here. Keep the walkway clear for the other "
        "visitors.",
        "Right, that checks out. Go on through. Have a good evening, and stay out of "
        "trouble.",
    ),
    "m-bg-clerk": (
        "Next, please. Hello, how can I help you today? Is that a return or an exchange?",
        "That will be twelve fifty. Would you like a bag? It's five cents extra, I'm afraid.",
        "Sorry, that size is out of stock. I can order it in for you, it'll take about a "
        "week.",
    ),
    "m-bg-oldman": (
        "Back in my day, you could buy a whole meal for a dollar and still have change for "
        "the jukebox.",
        "Pull up a chair, son. I've got all afternoon and a whole lot of stories you've "
        "never heard.",
        "You kids worry too much. Most things work themselves out, if you just give them a "
        "little time.",
    ),
    "m-bg-narrator": (
        "In the far north, there stood a city built of grey stone, and no one who lived "
        "there ever spoke of its founding.",
        "By morning, the snow had covered every road out of the valley, and the strangers "
        "were still asleep.",
        "It would be three years before anyone opened that letter, and by then, it was far "
        "too late.",
    ),
}

# Short sample line per voice (the "character sample" preview).
SAMPLES: dict[str, str] = {
    "f-mara": "Hey, you made it. Come in, I made way too much pasta again.",
    "f-celeste": "I don't do flattery, darling. Take the compliment.",
    "f-jess": "Did you just wink at me? That was terrible. Do it again.",
    "f-valentina": "I know what I want. So the real question is, do you?",
    "f-hana": "Welcome home. I warmed up the bath for you.",
    "f-iris": "Is this seat taken? I mean, you don't have to say yes.",
    "f-nadia": "Oh, you think you're charming. That's adorable.",
    "f-eleanor": "Walk with me in the garden. We can talk without being overheard.",
    "f-ava": "When I'm with you, everything feels louder. Brighter.",
    "f-seoyeon": "Come a little closer. Just breathe, and listen to the rain with me.",
    "m-daniel": "I don't really know what I'm doing here. But I know I want to try.",
    "m-adrian": "You're trying very hard not to smile. It isn't working.",
    "f-diane": "Let's keep this simple. You tell me what you need.",
    "f-sunny": "Guess what? I got the job! I start on Monday!",
    "f-raven": "I'm not mean. I'm accurate. There's a difference.",
    "f-kat": "I'm driving up the coast tonight. Want to come along?",
    "f-mei": "Um, excuse me. I think you dropped this. It's your pen.",
    "f-ingrid": "There's no wrong answer here. Take a moment.",
    "f-genevieve": "Darling, you simply must try the champagne. Divine.",
    "f-zoe": "Come on, come on, we're going to miss the start!",
    "f-helena": "I don't accept excuses. I accept results.",
    "f-rosa": "Come in, you're soaking wet! Sit by the stove.",
    "f-luna": "Don't look so suspicious. I've only borrowed your umbrella.",
    "f-roxy": "Dance with me. Just one song. I don't think you'll hate it.",
    "f-aiko": "Your tea is getting cold. Drink it while it is warm.",
    "f-anya": "You want to spar or just stand there? Come on.",
    "f-meera": "Sit. Draw a card. Let me tell you what it means.",
    "m-victor": "Please, have a seat. Can I offer you something to drink?",
    "m-leo": "Mate, you have to see this! I finally landed the trick.",
    "m-marcus": "Listen up. We've got one shot at this.",
    "m-ethan": "Hey, no rush. I'll put the kettle on.",
    "m-gregory": "You are late, and you are unprepared.",
    "f-bg-clerk": "Hi there, checking in? Can I get a name for the reservation?",
    "f-bg-barista": "Hi, what can I get started for you?",
    "f-bg-nurse": "You're doing much better today. Can I get you some water?",
    "f-bg-landlady": "Rent's due on the first, and I mean the first.",
    "f-bg-office": "Did you see the email? They moved the meeting again.",
    "f-bg-waitress": "Hiya, table for two? Follow me.",
    "f-bg-neighbour": "Oh, hi! A package of yours ended up at my door again.",
    "f-bg-shopowner": "Morning, love. The usual, is it?",
    "f-bg-teacher": "Alright, everyone, settle down. Phones away, please.",
    "f-bg-narrator": "The rain had stopped by the time she reached the old station.",
    "m-bg-bartender": "What'll it be, mate? Beer's on tap.",
    "m-bg-guard": "Sorry, this area's restricted.",
    "m-bg-clerk": "Next, please. How can I help you today?",
    "m-bg-oldman": "Pull up a chair, son. I've got all afternoon.",
    "m-bg-narrator": "In the far north, there stood a city built of grey stone.",
}

# The dialogue every voice is tested with after it is cloned (tools/voice_lab and the
# live test): (situation, line). Reaction tags are the ones OmniVoice itself understands
# on /v1/audio/speech ([laughter], [sigh]); [pause] / [slow] are not parsed there.
TEST_LINES: tuple[tuple[str, str], ...] = (
    ("casual", "Morning. Did you sleep alright? I made coffee, it's still hot if you want "
               "some."),
    ("question", "Wait, so where were you all afternoon? I tried calling you three times."),
    ("flirt", "You keep looking at my lips when I talk. Did you know that? I don't mind."),
    ("shy", "I, um, I wasn't sure if you'd want to come. But I'm really glad you did."),
    ("confession", "I love you. I've been trying to say it for weeks, and now it just came "
                   "out."),
    ("intimate", "Stay right here with me. Close your eyes. Just listen to my voice for a "
                 "while."),
    ("jealous", "Who was she? Don't tell me nobody. I saw the way she touched your arm."),
    ("angry", "No. You don't get to walk away from this. Not this time. You owe me an "
              "answer."),
    ("sad", "I really thought this time would be different. I'm so tired of being the one "
            "who gets left."),
    ("excited", "[laughter] No way, you actually did it! I can't believe it, that's "
                "amazing!"),
    ("reconcile", "[sigh] Okay. I'm still upset, but I don't want to fight anymore. Come "
                  "here."),
    ("long", "You know, I used to think falling for someone would feel like fireworks, loud "
             "and sudden. But with you it was quieter than that. It was the way you "
             "remembered little things, the way you waited for me, the way you made "
             "ordinary evenings feel like something I wanted to keep forever."),
)

# Which test lines each tier is checked with (main voices get all of them).
TEST_SETS: dict[str, tuple[str, ...]] = {
    "main": tuple(k for k, _ in TEST_LINES),
    "side": ("casual", "flirt", "intimate", "angry", "sad", "excited"),
    "background": ("casual", "question", "long"),
}


def test_lines(tier: str) -> list[tuple[str, str]]:
    keys = TEST_SETS.get(tier, TEST_SETS["background"])
    return [(k, t) for k, t in TEST_LINES if k in keys]


def takes(pid: str, edits: dict | None = None) -> tuple[str, ...]:
    """A voice's passages: the user's edited version if there is one, else the default.
    () for a voice without a script (a user's own voice)."""
    e = (edits or {}).get(pid)
    if isinstance(e, (list, tuple)) and len(e) >= 3 and all(isinstance(t, str) for t in e):
        return tuple(e)
    return REF_SCRIPTS.get(pid, ())


def word_count(text: str) -> int:
    return len(text.split())
