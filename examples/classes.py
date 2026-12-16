class Animal:
    def __init__(self, nom):
        self.nom = nom

    def parler(self):
        return "L'animal fait un son."
class fruit:
    def __init__(self, nom):
        self.nom = nom

    def parler(self):
        return "Le fruit ne parle pas."
class apple(fruit):
    def parler(self):
        return "Le fruit est une pomme."



class Chat(Animal):
    def parler(self):
        return "Miaou !"



class Chien(Animal):
    def parler(self):
        return "Woof !"

class Oiseau(Animal):
    def parler(self):
        return "Cui-cui !"  